# Combat — Status

**Combat on levels (#5424, ADR-5424-B):** damage, healing, toughness, the barrier pool, clash
difficulty and anima cost are all levels now. A hit is read once from the damage range at the
attacker's level plus the technique's size, every boost and the impact grade's share, then cut by
the mitigation the gap to the target's toughness picks. A hit with several damage parts has one
level, and each part takes the slice of its range that its own size earns, so splitting a
technique into parts never adds damage. The hit's one impact roll meets the target's toughness
averaged across the parts' damage types, each weighted by its slice (`hit_toughness`): an 80
percent fire and 20 percent physical hit against fire toughness 6 and physical toughness 4 is
rolled against 5.6, whatever order the parts were authored in. Mitigation stays per part. A part
that dealt nothing is left out of the Strike's parts line. Built: the damage level and impact roll
(`world/combat/services/damage_level.py`), the player defense roll and toughness roll, the barrier
pool, clashes on difficulty, combos across rounds, Soulfray death by a failed check, heals on the
cast roll, and the anima cost multiplier. Built since (#5671, ADR-5671): every source that makes a
cast stronger raises its damage and healing level, fight intensity raises them too, and enemies
who attack first out of a standoff ambush the party. Migration `0108` first sets a default damage size (Large) on every damage row that had a
budget and no size, then the removal migration (`0109`) drops the damage budget columns on every damage profile, `DamageSuccessLevelMultiplier`,
`PenetrationOutcomeFactor`, the strain commitment, the strain anima curve, the movement
mitigation leak and the clash push and cap columns, and `0110` seeds the placeholder level tables
where they are empty. The numbers are placeholders: staff re-author the removed values (ADR-0237,
deliberate discard signed off 2026-12-06). Still open: the flat pull, kindled, covenant bonus and
item gear columns stay, because companion capacity, passive stat bonuses and non-combat targets
still read them.

**Defense piercing (#4575):** shared authored profiles can skip armor-like soak
without bonus against zero soak, shift signed resistance toward vulnerability per
hit, and bypass a ward for the whole technique including its conditions. NPC and
PC damage seams accept the hit controls; existing targeting and combo probing
rules remain in force. See [defense piercing](../systems/magic.md).

**Status:** core party and duel combat ship end-to-end, on both telnet and web — the GM lifecycle
(start an encounter, spawn an NPC opponent, add/remove a PC, manual round control) got its web
surface in #3067, closing the last "server-only" gap in the party-combat REST API; **removing/
despawning a spawned NPC opponent mid-fight is now symmetric with `remove_participant`** (#3382 —
`world.combat.services.remove_opponent`, web `CombatEncounterViewSet.remove_opponent`, telnet
`encounter removenpc`, `GMEncounterControls`' Opponents list) — the one asymmetric hole the
2026-08-26 combat audit flagged in the roster-management set; the authored
effect palette shipped (#1584, combat-wired for battlefield shaping by #2206); the frontier is
embodied combat (companions, mounts, war) and *proving* the WIRED-UNPROVEN paths — not the round
engine. **Battles are now fully web-playable (#3389):** the round-action declaration panel (all 12
`BattleActionKind`s), GM round-lifecycle controls (begin/resolve/conclude), and Champion-duel
challenge issuance all shipped a web surface, alongside the pre-existing Battle staging
`StagingPanel` (#2010) — `CmdBattle` is no longer required to fight a war from the browser; see
`docs/systems/battles.md`'s [Web surface (#2009)](../systems/battles.md#web-surface-2009) section.
**Fights go on to their end (#5753):** a duel between two players, and any fight in a scene
with no GM (one a hostile cast began, or a mission's), is on Ready pace and opens its next
round by itself; with a GM, the web's Begin Round shows between rounds on every pace. Every
choice that makes a fighter ready can be the one that resolves the round, a fighter who cannot
act or is busy with a longer technique is not waited for, and a flight ends a duel. A duelist whose
opponent is away (no connection, `afk`, or idle) may end the duel, and nobody wins it (#5840).
Still open:
a fight waits for a fighter who is away, and a flight is rolled when the round resolves, so a
mission party with a member away needs staff to end the fight. The owner has decided that an
absent character in a mission fight does a plain default action; that is its own issue (#5841).

**Fights finish their rounds (#5770):** a fighter who was beaten, knocked out or killed, or who
fled, takes no further turn in that round. One knocked out also gives no further help in it: her
declared Interpose, Succor and Cover do nothing, and an unconscious character can declare none of
them, nor a Taunt, Demoralize, Parley, Rally or use of an item. A fight or battle that paused for
a lost connection goes on when everybody still fighting is back, and says whom it waits for; a
GM's own pause stays. In a fight a knockout counts the fight's rounds. A Timed round ends within
about 30 seconds of its timer.

**Lethal NPC duels are reachable (#3068):**
`world.combat.duels.create_lethal_duel` — previously a zero-caller service, flagged unreachable by
the 2026-08-08 combat audit — now has a real GM-initiated caller: a GM proposes a climactic
PC-vs-significant-NPC duel (web `GMEncounterControls` "Start Lethal Duel" dialog / telnet `encounter
duel`), and the targeted player's own accept (never the GM) is what opens the encounter, reusing the
existing PC-vs-PC `DuelChallenge`/`DuelChallengeNotifier` consent machinery. The Battle
champion-duel path remains the other, player-initiated caller, preserved unchanged. See
`docs/systems/combat.md` ("Duels") for the rules.

This is the combat **status map**. Per-capability tiers, the MVP bar, and sequencing live in the
[`player-capability-ledger.md`](player-capability-ledger.md) (the spine — read it first). The
scope-by-scope build record is archived in [`combat-build-history.md`](combat-build-history.md). When
this doc, the ledger, and the code disagree, the **code wins**, then the ledger.

## MVP bar (the no-improv tenet)

Anything a player should plausibly do in a fight — or any event that can happen (a war) — must have a
real system; never a GM winging it. A combat capability is "done" only when an **E2E asserts the
outcome** (a closed issue or a "SHIPPED" line is not proof). See the ledger's governing tenets.

## What's PROVEN (trust these)

- Damage technique cast at an NPC drops its health (telnet → resolve_round).
- DEFEND halves / INTERPOSE zeroes incoming damage.
- SUCCOR shelters a named ally from a round-ticked environmental hazard, in both combat and
  non-combat scene rounds (#1744, ADR-0069) — the environmental-DoT sibling of INTERPOSE.
  Reachable from web since #3381 (`YourTurn`'s Succor ally picker, generic registry dispatch
  — `combat_succor` had no web caller before, registry-only). The scene-round siblings
  (`scene_succor`/`scene_interpose`, #1744/#1316) got their web surface in #3448:
  Succor/Interpose items on `PersonaContextMenu`, dispatching through the same generic
  registry seam with the target persona's name as `ally_name` — previously telnet-only.
- **Guardian reactions — best-of check selection and technique-guardian BARRIER (#2207),
  two journey tests.** Interpose's Melee-Defense twin (seeded per interpose capability,
  `interpose_content.py`) is reachable on the REAL dispatch path:
  `dispatch_capability_reaction(select_best_check_rating=True)` rates each guardian's real
  available reaction actions via `compute_check_rating` and picks the higher-rated one, never
  inventing an action — proven by a duelist-statted guardian rolling Melee Defense and a
  reflexes-statted guardian rolling Reflexes (`InterposeBestOfCheckRealPathTest`,
  `world/combat/tests/test_guardian_reactions.py`). **That test is `@tag("postgres")`** —
  `apply_condition`'s capability grant uses DISTINCT ON, so its first real gate is CI parity,
  not the local SQLite fast tier. Separately, a guardian can declare Interpose "with" a known
  protective technique (`declare_interpose(technique=...)`); the BARRIER flavor's real
  resolution (guardian's own cast check via `resolve_cast_check`, anima debited instead
  of fatigue, ally damage zeroed) is journey-proven (`TechniqueGuardianBarrierResolutionTest`,
  SQLite tier). See ADR-0118 for why the technique-guardian roll happens outside
  `use_technique`. **Consented Soulfray path (#3573, ADR-0255):** a guardian who
  set `confirm_soulfray_risk` at declaration (or a ward stamped `soulfray_consented`
  at cast time) can keep firing past zero anima - the fire debits into deficit and
  accrues Soulfray through the same `accumulate_soulfray` `use_technique` uses,
  instead of fizzling; unconsented behavior is unchanged.
- **Reactive protections narrate their own fizzles and lapses (#3574, ADR-0271).** The
  technique-guardian anima fizzle, the reaction-budget declines (landing hit and Sent Flying
  catch), upkeep lapses and the standing-ward fizzle in `_try_spend_reactive` all tell the
  people they concern through `narrate_privately` (new in scenes, extracted from the
  dormant-vow whisper) plus a numberless room line where the table could see it. Guard panel
  shows `guard-unaffordable-hint` when anima is below the selected technique's fee.
- **Redirects — away / chosen-enemy / volatile-object detonation (#2210, ADR-0124),
  SQLite tier.** A guardian's REDIRECT-flavor technique (Mirror Ward-style reflection —
  previously rejected at declaration, now the third resolved flavor alongside BARRIER
  and BLINK) declares its saved-damage destination at `declare_interpose` time:
  `redirect_opponent_target` (a `CombatOpponent`, structurally never a PC — ADR-0023) or
  `redirect_object_target` (an ObjectDB that must be "volatile" — carries an
  `ObjectProperty` whose `Property` has a `PropertyDetonation` sidecar,
  `world.mechanics.services.volatile_object_property`). At resolution,
  `saved = amount_before - payload.amount` after the shared tri-level grade routes to
  the destination — clean-enemy full amount, partial-enemy half, defeated-enemy or
  consumed/moved/position-less object degrades to "away" (the universal fallback).
  Volatile-object detonation goes through the one shared service
  `world.combat.services.detonation.detonate_volatile_object` (#4154), which every
  trigger uses. Only active ENEMY-allegiance opponents at the object's spot are caught
  (`caught_by_detonation`); player characters and ally opponents there take nothing.
  The redirect is untiered: every consequence in `PropertyDetonation.consequence_pool`
  fires, each DEAL_DAMAGE through `apply_damage_to_opponent` per caught enemy, and the
  other effects apply once against the object's spot. Then the triggering `ObjectProperty`
  is deleted (one-shot) and the room gets one line, "<persona> sets off <object>: <n>
  enemies caught."
  Journey-proven end-to-end (`world/combat/tests/test_redirect_resolution.py`,
  `actions/tests/test_combat_maneuvers.py::InterposeRedirectDispatchSeamTest` —
  the last one drives the real `InterposeAction.run()` seam, not just the service
  call). Telnet: `combat interpose [ally] [with <technique>] [into <destination>]`.
  Web: the Guard panel's technique picker no longer excludes `redirect`; picking one
  reveals a destination select sourced from `EncounterDetailSerializer.
  volatile_objects` + `encounter.opponents`.
- **Setting off a volatile object in a fight (#4154, ADR-4154-A, amends ADR-0124),
  SQLite tier, journey-proven** (`integration_tests/test_setting_off_volatile_objects_
  journeys.py`, `test_volatile_object_kind_builder_journeys.py`). Any character whose
  capability has an `Application` on a volatile object's property can set it off: a
  trait- or condition-based attempt is declared as the round's action
  (`_declare_world_interaction`) and, when the round resolves, a winning check fires the
  detonation pool for its outcome tier; a technique that grants such a capability can be
  cast at the object (`CombatRoundAction.volatile_object_target`) for the cast's own damage
  times `PropertyDetonation.amplify_percent` / 100. Both triggers need the character at the
  object's spot or one step away (a cast uses the technique's reach, checked at declaration
  and at resolution). The blast catches only active enemies at the spot, never the setter's
  own side (the guardian redirect follows the same rule), the blast counts for spectacle
  and the room line names the setter. A failed attempt sets nothing off. Telnet `apply
  <capability> to <object>` and `cast <technique> at <object>`; the combat screen lists "Set off" rows and
  draws volatile objects on the battle map; staff author a kind on the Volatile object
  kind builder page. Not built: equipment as a capability source (#4445, so a carried torch
  or crowbar cannot yet set an object off), hidden volatile objects revealed by a check,
  chain reactions.
- **Telegraphed enemy wind-ups + reaction economy (#2637, #2639, ADR-0161),
  SQLite tier, journey-proven.** A `ThreatPoolEntry.windup_rounds > 0` entry telegraphs
  instead of landing same-round — declares a `PendingOpponentAttack` (dual-dispatch
  WS+telnet broadcast), can be wrecked (downgraded, not cancelled outright until 3
  downgrades) by a PC hit on the winding-up opponent before it matures, then resolves
  through the ordinary NPC-attack pipeline with `damage_scale` applied
  (`world/combat/tests/test_windup_lifecycle.py`: declare→pending→telegraph unmocked
  telnet, cooldown bookkeeping, maturation ladder at 0/1/2/3 downgrades, the
  interception rider, auto-callout). `CovenantRole.calls_out_windups` auto-calls at
  most one wind-up per round per encounter (v1 partially-passive — player-directed
  WHICH-to-call is a follow-up). Since #3572 every telegraph names its target and
  pending wind-ups are visible on the rail (threat strip with Guard/Strike prefills)
  and in the telnet `combat` hub. `Situation.ENEMY_WINDUP_UNDERWAY`/
  `ENEMY_WINDUP_CALLED_OUT` are live evaluators. Separately, `ABSORPTION_CAP_PER_MOMENT`
  (2) gates the shared interpose fire seam (a third answer on one payload declines); the
  per-participant reaction cap that sat beside it is gone since #4676 (a later reaction
  is a harder roll instead, `world/combat/tests/test_reaction_economy.py`). In-PR investigation found
  `select_npc_actions` had zero production callers — `resolve_round` now auto-selects
  as a conservative fallback when a round has no NPC selection yet (see ADR-0161).
- **PC sustained actions — the wind-up mirror, for a PC's own commitments (#2705,
  ADR-0190, extends ADR-0161), SQLite tier, journey-proven.** A `Technique.windup_rounds
  > 0` technique, or a ritual whose `RitualCheckConfig.sustained_rounds > 0`, defers
  instead of resolving same-round: declaring rolls Concentration ONCE
  (`perform_check_with_modifiers`, so the 26 authored `ConditionCheckModifier` rows on
  Concentration actually apply) to size a pool, then telegraphs a `SustainedAction`
  (#5424: the pool is the barrier-pool lane value at the commitment's level, plus the
  roll grade's `impact_share`, kept in `absorption_budget`; before #5424 it was `clamp(2 +
  success_level, 0, 4)` hits). Every landing hit on the sustaining participant wears the
  pool by its damage (`downgrades` holds the damage taken; `world/combat/tests/test_sustained_erosion.py`);
  at maturation the commitment either holds — a winding-up technique clones its declaring
  `CombatRoundAction` into the maturation round (resetting `from_entrance`/`maneuver`/
  `item_instance`, preserving `confirm_soulfray_risk` and the cast geometry FKs), a
  ritual dispatches its authored SERVICE/FLOW/CEREMONY payload via the newly-shared
  `dispatch_ritual` — or breaks with no refund when `downgrades > 0 and downgrades >=
  absorption_budget` (a landing hit is required, not just the floor — a Critical-Failure
  budget of 0 breaks on the first hit, never an untouched commitment;
  `world/combat/tests/test_sustained_maturation.py`). Sustaining occupies the
  participant's action: `declare_action` raises while a not-yet-matured commitment is
  still pending, whichever round it was declared in — including its own maturation round
  and a same-round RITUAL commitment (`world/combat/tests/test_sustained_declaration.py`,
  `world/combat/tests/test_sustained_ritual_declaration.py`). Unlike the NPC
  side there is no damage ramp — full effect or nothing (ADR-0190, D1). A ritual is
  invoked, not declared, so it reaches the same deferral through a separate door,
  `try_declare_sustained_ritual` (`PerformRitualAction.execute()`, after components are
  consumed and before dispatch); a ritual invoked with non-empty kwargs never defers
  (ADR-0007 — no JSON field to replay them at maturation) and dispatches immediately, as
  today (`world/magic/tests/test_perform_ritual_action_sustained.py`,
  `world/combat/tests/test_sustained_ritual_declaration.py`). An encounter completing
  early (last enemy down, GM-abandoned, everyone flees) breaks every still-pending
  `SustainedAction` via `cleanup_completed_encounter` instead of orphaning it
  (`world/combat/tests/test_cleanup_completed_encounter.py`) — post-launch adversarial-
  review hardening (#2705), five fixes: the off-by-one maturation-round guard gap, an
  unscoped delete that stranded a sustained ritual's consumed components, orphaned rows
  on early completion, a stale `from_entrance`/`maneuver`/`item_instance` maturation
  clone, and a budget-0 commitment breaking even when never hit.
- **Sent Flying — consequence events in flight (#2638, ADR-0162), SQLite tier
  (except the marker-application/plummet-handoff paths, tagged postgres for the same
  `apply_condition` DISTINCT ON reason the plummet suite already carries), journey-proven.**
  A `ThreatPoolEntry.sends_flying` entry that lands damage > 0 applies the seeded "Sent
  Flying" marker condition — a produced, reactable moment (dual-dispatch broadcast),
  immediately answerable by an armed guardian INTERPOSE (budget-gated, no roll — a mid-air
  catch is a binary rescue). Left unanswered, it resolves explicitly at the end of
  `resolve_round`: a plummet if the victim's room has a CHASM Position (handed off entirely
  to the existing #1228 descent + Catch the Faller machinery), else a hard-landing Physical
  impact at `SENT_FLYING_IMPACT_FRACTION` (0.5) of the triggering hit, unremarked
  (`world/combat/tests/test_sent_flying.py`: trigger + catch + unanswered impact + plummet
  chain + sends_flying=False never-triggers). `Situation.ALLY_SENT_FLYING` is a live
  evaluator. Clones the plummet pattern (marker + reactable window + explicit resolution)
  as the reusable template for future consequence events — the first of its family.
  Folded in: a pre-existing `_try_interpose` bug where a guard-anyone
  (`focused_ally_target=None`) declaration could never actually fire (Django drops a `None`
  member of `field__in=[...]`) is fixed alongside the new catch seam's identical query shape.
- Escalation → Audere offer → accept → real power change.
- **Strain on ordinary casts (#3446), removed by #5424.** The push-yourself anima overcommit
  (`strain_commitment`, telnet `cast ... strain=<n>`, the declaration card's strain slider) is
  gone: a cast costs the technique's own anima at the multiplier its level gap picks
  (ADR-5424), and migration `0109` drops the column.
- **Burning resonance on a pull (#4736).** A focused cast or a clash contribution that declares
  a thread pull may add `burn=<resonance>:<points>[,...]` (telnet) or `pull_burn` (web dispatch, a list of
  `{resonance_id, points}`; one part per resonance she holds since #5347). The burn is rolled,
  debited and valued when the action is declared, stored as `PullBurnPart` rows on `CombatPull`, and strains only that
  action at resolution (`use_technique(combat_burn_for=)`; clash passes `CLASH`, the round's cast
  `CAST`). Also fixed: `CombatRoundContext._record_combat_declaration` dropped the web
  declaration's `pull_*` kwargs, so a focused-cast pull from the web was never committed; it now
  is (`_commit_focused_pull`). See `docs/systems/magic.md` "Burning Resonance as a Strain Option".
- Dramatic surge (ally mortal peril / hated foe / high stakes) → provable intensity spike →
  stronger next cast; visible in the web combat panel and telnet room log (#2013).
- Multi-PC group combos (effect-type × resonance).
- **Combos are no longer a blind button (#3553).** `scan_round_combos` lists every combo
  taking shape this round slot by slot (requirement, filler, open), with the
  `bonus_damage`/`bypass_soak` rider; a known combo with open slots is listed as a
  "needs one more: Defense" hint while the round is open (knowledge counts before the
  knower declares; unknown combos stay hidden until complete). Web `ComboRow` is a slot
  strip with avatars; telnet `combat combos` prints the same composition. No new models.
- **Ward your allies (#2208, ADR-0118).** Aegis Field / Mirror Ward / Phase Step each gained
  an ALLY-single (Aegis Ward, Mirror Vigil, Phase Guard — castable in or out of combat) and an
  ALLY-`FILTERED_GROUP` party-preparation variant (Aegis Communion, Mirror Communion, Phase
  Communion — out-of-combat only, consent-free per ADR-0045; party `anima_cost` is 2x the
  single variant's), reusing the existing three `ConditionTemplate` rows with no new
  ConditionTemplates/triggers/flows. Both reactive-cost paths (fire and round upkeep) now
  debit the caster (`ConditionInstance.source_character`), falling back to the bearer for
  self-cast wards, so an ally ward strains its caster rather than a free ride for the ally;
  an upkeep payer who can't afford the round cost lapses the ward. No in-combat party AoE —
  deliberately not built.
- **Rampart living barriers (#2209, epic #2040 decision 3, ADR-0125).** A position-anchored
  `Rampart` entity (`world.areas.positioning`) with a shared `integrity`/`max_integrity` pool
  covers everyone at its `Position`, faction-blind like ADR-0109's obstacles. Interception
  (`apply_rampart_interception`) chips it at the top of both damage-application seams, before
  `DAMAGE_PRE_APPLY` and ahead of personal reactives/Guardian reactions; a sustained barrage
  instead opens a WARD `Clash` bound to the Rampart (`Clash.rampart`), whose progress syncs
  the same integrity pool. Four authored elemental profiles (Stone/seal-edges, Wind/missile-
  ward, Fire/melee-retaliation, Thorn/grasping) ship via the effect palette
  (`ensure_rampart_content`), each with its own "Raise Rampart" technique. Crack-state
  (INTACT/CRACKED/CRUMBLING) renders on the tactical map as a colored ring
  (`PositionMapNode`, #2209).
- **On-use items as a round action (#2023/#2120).** `combat use <item> [on <target>]`
  (telnet) declares a USE_ITEM `CombatRoundAction` through the shared `combat_use`
  REGISTRY action; round resolution dispatches the real `UseItemAction` with the declared
  target threaded through (a healing potion declared on an ally provably lands on the
  ally, not the user — the #2120 target-forwarding fix) and decrements the item charge
  (journey tests in `world/combat/tests/test_combat_maneuvers_e2e.py` +
  `test_use_item_maneuver.py`). The dedicated `POST /api/combat/{pk}/use_item/` REST
  action existed server-side too but had no frontend caller — `frontend/src/inventory/
  hooks/useUseItem.ts` called the separate non-combat item-use endpoint instead, never
  threading a combat target or spending the round action. Closed by #3381: `YourTurn`'s
  Use Item control (item picker filtered to `is_usable` + an optional self/ally/opponent
  target select) dispatches through the generic registry seam (`combat_use`), not the
  dedicated REST action — see Decision 1 in the issue's spec for why generic dispatch was
  picked as the uniform path going forward.
- **GM mid-encounter settings (#3383).** `stakes_level`/`risk_level`/`pace_mode`/
  `pace_timer_minutes` were writable model fields with no GM-facing write path (flagged by
  the 2026-08-26 combat audit) — every encounter ran at the model defaults for its whole
  life. `world.combat.services.update_encounter_settings` is the shared seam: web
  `PATCH /api/combat/{id}/settings/` (`CombatEncounterViewSet.update_settings`) and telnet
  `encounter stakes|risk|pace|timer <value>` (`UpdateEncounterSettingsAction`) both converge
  on it, gated the same as every other GM lifecycle mutation (`IsEncounterGMOrStaff` /
  `_actor_may_gm_encounter`). Stakes/risk changes gate only *future* `add_opponent` spawns —
  already-spawned `CombatOpponent` stat blocks are never retroactively rescaled (no existing
  recompute seam). Flipping into TIMED mid-round resets `round_started_at` to a fresh window;
  flipping into READY calls the existing `maybe_resolve_on_ready` seam in the same call, so a
  round where everyone already readied up resolves immediately.
- **Boss state, held-back line, curve write (#3552).** The engine tracked phase, enrage,
  break bar and morale that nobody at the table could see. Built: GM-only readouts on the
  opponent row (`OpponentSerializer` behind `_is_gm_or_staff`), player badges derived from
  narrated state (`Phase n`, `Enraged`, `Wall broken`), a room line on every phase
  transition (the never-read `BossPhase.description`, else generic, plus an enrage line;
  not curve-gated, unlike the ADR-0098 surge which never names the boss), a
  "holds back" OUTCOME line for a silent PC under TIMED/MANUAL, and the escalation curve
  as a GM write on `update_encounter_settings` (web settings select fed by
  `GET /api/combat/escalation-curves/`; telnet `encounter curve <name|suggested>`). Open:
  an encounter-wide momentum indicator, and what "morale" should mean for a boss
  (Tehom, 2026-09-04: reductive, inherited from battles; revisit).
- **Ready-mode early resolution (#2120).** In `PaceMode.READY`, the round resolves the
  moment every ACTIVE participant is ready (`maybe_resolve_on_ready`, wired into
  `combat ready` / the web `ready` endpoint via `ReadyAction`); a lone ready participant
  provably does not trigger it (`world/combat/tests/test_pace_mode_ready.py`). TIMED keeps
  the game-clock sweep; MANUAL keeps GM-only resolution. The REST `ready` endpoint existed
  server-side from #2120, but the web client never called it — `YourTurn`'s "Submit
  declarations" button only declared the round action (which resets `is_ready=False`) and
  never dispatched `combat_ready` after, so READY-pace early resolution could not fire from
  web. Closed by #3067: submit now dispatches `combat_ready` afterward, but only in READY
  pace — TIMED/MANUAL behavior is unchanged.
- **Tactical placement, end-to-end (#2005).** Voluntary `take_position` (entry onto the
  position graph), GM `gm_place_in_position` (unchecked staging teleport), and positioned
  opponent spawn (`add_opponent(..., position=...)`) close the last placement gaps —
  ADJACENT-reach technique gating now binds against a real, populated position graph rather
  than defaulting everyone to the same spot (journey test in `world/combat/tests/
  test_declare_reach_gate.py`). Full telnet parity: `position` / `position <name>`
  (`CmdPosition`) lists/takes/moves the same way the web position panel does.
- **GM mid-fight repositioning (#3385).** `gm_place_in_position` was registered and tested
  since #2005 but reachable from nowhere — no telnet verb, no web click handler, and the web
  `_positioning_actions` adapter deliberately excluded it. Closed: the
  `_gm_place_in_position_actions` web adapter (`actions/player_interface.py`) surfaces it
  through the same registry-key-filter pattern as `set_the_stage`; `TacticalMap` gained an
  `onGMPlace` click-to-place prop consumed by a "Place" toggle + target picker on both
  `CombatTacticalMap` and `SceneTacticalMap` (so GM staging/unsticking works in and out of an
  active `CombatEncounter`); telnet gained `position/place <target>=<position name>`
  (`CmdPosition`, not `CmdEncounter` — the gate is scene-GM, not encounter-scoped); and
  `encounter add` gained an optional trailing position token, closing telnet's last gap with
  the web `AddOpponentDialog`.
- **Technique-driven combat entrance (#2183, ADR-0113).** A hostile technique cast made
  as an entrance (`entry <technique>=<target>`) seeds/feeds the encounter exactly like a
  normal declared hostile cast, additionally stamping `CombatRoundAction.from_entrance`
  so round resolution can fire the GM-facing Dramatic Moment Suggestion check once the
  real success level is known (`_maybe_suggest_entrance_dramatic_moment`,
  `world/combat/services/`; journey test:
  `world/scenes/tests/test_entrance_cast_threading.py`
  ::`test_accepted_hostile_entrance_declaration_marked_from_entrance`). A *benign*
  entrance cast that lands on an already-embattled ally seats the caster into the fight
  (`seed_or_feed_encounter_from_benign_intervention`) with no opponent row and no stakes
  lock — the cast already resolved standalone; this only adds the intervener to the
  scene's live encounter. See [magic.md](../systems/magic.md#technique-entrance-2183).
- **Tactical encounter map — spatial rendering (#2006).** The position graph (#2005) is
  now rendered, not just listed: `TacticalMap` (`frontend/src/areas/components/`), a
  read-only `@xyflow/react` canvas with occupant avatars per node, edges styled by
  passability/gating, and click-to-move via the existing `move_to_position`/
  `take_position` actions. `SceneTacticalMap` replaced the old `RoomPositionsPanel`
  text-list UI on the scene page; `CombatTacticalMap` mounted as a "Map" tab in
  `CombatRail`'s right rail until #4670 made it the main view of a fight; `CombatRail` renders
  in-scene on `/scenes/:id` (#2197; the dedicated `CombatScenePage` route is gone).
  Both `SceneDetail`
  and `EncounterDetail` now serve the full node+edge graph (`position_nodes`/
  `position_edges`, via the new `position_graph(room)` service) — unlike the
  ADJACENT-reach-only `position_adjacency`, this keeps impassable/gated edges so
  obstacles are visible. See [areas.md](../systems/areas.md#frontend-built--wired).
  **Combat layout (#3557, 2026-09-05):** during an encounter the page shows one map (the
  rail's, with dimmed bystanders merged from the scene), the GM's fight levers live in a
  rail GM tab (`CombatGMTab`), and the idle header stack folds behind a "Scene tools"
  accordion; ADR-0274.
- **Tactical map draws what the encounter already knows (#3555).** Engagement locks,
  cover and distance were in `EncounterDetail` but not on the map. Now: both sides of
  an engagement lock carry a `locked` glyph on their avatar and an animated link edge
  joins their positions (the combatants list badges the PC row too, not just the
  opponent row); every occupant of a rampart-covered node gets a behind-cover glyph, and
  a declared cover maneuver marks coverer and covered ally; the target picker's
  out-of-reach buttons say how far ("2 positions away", or "no path") via
  `hopDistance` in `combat/reach.ts`. Frontend only, no model change.
- **Cast-position targeting for the position-consuming effect palette (#2206).**
  Barricade/Phase Jump/Force Grip previously embedded a placeholder
  `destination_position_id=0` at seed time (no runtime destination selection); a player
  now declares a real `areas.Position` (single point for Phase Jump/Force Grip, an
  endpoint pair for Barricade) at cast-declaration time. `resolve_cast_position_params`
  validates room-scope + technique reach; the three FKs (`cast_destination`/
  `cast_position_a`/`cast_position_b`) persist on the `CombatRoundAction` and are
  forwarded through `CombatTechniqueResolver._apply_conditions` into the shared
  `apply_technique_conditions` seam. Root-cause fix in the conditions layer: position ids
  are now stamped onto the `ConditionInstance` (`_stamp_cast_positions`) **before**
  `CONDITION_APPLIED` fires, replacing a post-hoc helper that raced same-event reactive
  handlers — this also fixed the previously-broken non-combat live path. Frontend: a
  reach-greyed, shape-aware Positions picker in `ActionDeclarationCard` plus map-click
  picking on the tactical map. Telnet needed no changes — #2019's `position=` grammar now
  actually reaches validation/persistence in combat. Journey-tested at the round seam
  (`world/combat/tests/test_cast_position_declaration.py`: foreign-room rejection +
  full declare → resolve → condition → sealed-edge for Barricade). Non-combat web casting
  still has no position picker (telnet-only there). See
  [magic.md](../systems/magic.md) (Effect Palette) and [combat.md](../systems/combat.md#choosing-a-destination) for the full wiring.
- **Walls have integrity, gated walls can be crossed, a fallen Rampart opens (#4606, slice 1
  of #4576).** Every conjured wall now carries `PositionEdge.integrity`/`max_integrity`; a
  Barricade's comes from `CONJURED_WALL_BASE_INTEGRITY` plus the cast's power term, and it is
  gated by an authored "Conjured Barrier" challenge (climb over, seeded by the
  `conjured_barrier` Big Button cluster and made in production by the default-rows button, #5662). The walker rule (`edge_blocks_crossing`) reads a
  sealed edge whose challenge is resolved as open, so ADR-0109's counterplay finally works:
  before this a sealed, gated edge was blocked absolutely and its climb never listed. A
  Rampart's seals link back to it (`source_rampart`), and its collapse (interception or ward
  clash), expiry or scene-end teardown opens every edge it sealed, except one a later spell
  took over. `damage_barrier` is the one seam for wall damage; its plain-wall caller is the
  NPC bash step in slice 4. The tactical map labels a wall with its strength. Journeys:
  `src/integration_tests/test_crossing_a_wall_journeys.py`.
- **NPCs move on the battle map, melee reach is real, PCs and NPCs share a hop budget (#4607,
  slice 2 of #4576, ADR-4607-A).** Selection writes a `CombatOpponentMove` plan for every
  active opponent every round, even one with nothing in reach; in its slot the opponent walks
  a real route (`find_path` over `edge_crossing_cost`, by its creature template's
  `traversal`) up to `speed_hops`, then strikes. Its targets are re-fit to live reach before
  each attack (`strike_reaches`: melee adjacent, missile room-wide), re-picked by the entry's
  mode when the target left, and the row says "{name} cannot reach anyone." when nobody is in
  reach. Walkers route around walls, climbers and leapers cross a wall with a way past it for
  one extra hop, fliers go over through the aerial layer and stop at a `flight_ward_level` they do not out-level. A PC in an
  active encounter moves only while declaring, one hop per `MOVEMENT_PER_HOP` of movement
  capability (one for a mortal), and the web move list shows the hops left or the refusal; a PC
  strike whose target left reach before its slot fizzles for free. `CreatureTemplate` gained
  `tactics`, `speed_hops` and `traversal` (staff-authored, exported with the content).
  Journeys: `src/integration_tests/test_npcs_close_in_journeys.py`. Slice 4 (#4609) reads
  `tactics` and writes the other move kinds.
- **Roofs and screens stop strikes, the waiting strike, and grounded fliers fall (#4608, slice
  3 of #4576, ADR-4608-A).** Positions and blueprint positions carry `is_roofed` and
  `screens_ranged`. No strike passes between the air and a roofed position, both ways, and a
  flier cannot fly straight down into it, so an NPC flier lands beside it to strike; a missile
  or room-wide strike at a screened position comes only from it or the position beside it.
  The tactical map badges both and shows the viewer's hops left. A PC can wait for an opening
  (`combat await <technique>`, the web Wait for an Opening control) with a melee technique as
  the round's one action: the strike fires at most once, first, when an enemy ends a hop in
  reach or attacks the waiter, and a strike that drops the enemy cancels its attack; when
  nothing comes it says so and costs nothing. `REMOVE_FLIGHT` now drops a flier through the
  plummet rules: a PC gets the catch window, an NPC lands at once with the fall damage on its
  health. NPC waiting strikes fire through the same path from the WAIT plans slice 4 writes.
  Journeys: `src/integration_tests/test_cover_and_the_waiting_strike_journeys.py`.
- **Enemies fight by their wits, and none idles (#4609, slice 4 of #4576, ADR-4609-A).** The
  tactics ladder (`combat/services/npc/npc_tactics.py`) reads each creature template's
  `tactics`. A broken enemy backs away over real hops toward the position farthest from the
  party and leaves once nobody can strike it there by their real reach (an archer's shot
  counts), or after two rounds of it; cornered, it fights. An
  enemy hit by an attacker it cannot answer runs for a roofed or screened position (every
  level: cover is instinct; a tactical one keeps an ally beside it) and fights from there. With
  nobody in reach it walks toward a position its strikes land from; a wall in the way is
  battered when the group can bring it down in three rounds, or always by a mindless creature,
  and otherwise gone around. With nothing nearer to reach a cunning or tactical enemy waits
  once for an opening and then bashes the wall anyway (a mindless one bashes at once), and an enemy with nothing left to do says it strains
  against the wall. A cunning or tactical enemy spends a net or other grounding entry on a
  flier it cannot otherwise reach; a mindless one never does. Every unanswered hit costs the
  struck enemy morale. The three numbers live in the `NpcTacticsConfig` staff row. Journeys:
  `src/integration_tests/test_npc_tactics_journeys.py`; the progress guarantee is fuzzed in
  `src/integration_tests/fuzz/test_npc_progress_fuzz.py`. This completes #4576.
- **Movement by capability and held ground (#4663, slice 2 of #4651, ADR-4663).** A player
  character moves by her capabilities: a capability source matching an application with a way
  of moving (since #5066; before it, `CapabilityType.traversal` on the capability row), from a
  technique, condition, species or distinction, lets her climb or leap a walled edge for its hops, take flight
  and land (`take_flight`, `land`, telnet `position/fly`, `position/land`), with the roof rule
  on both. Ground a ready enemy holds stops a player character who enters it, however she moves
  on the ground (walking, climbing or leaping; landing in it too); NPCs do not roll, so an NPC
  walker or climber stops there and an NPC flier or leaper passes (`held_ground.py`; routing
  treats it as the end of a route). A character with a matching
  capability can roll to get past instead (`pass_held_ground`, telnet `position/pass <name>`):
  clean, past at the template's price, or stopped in the place. Staff set the challenge on the
  `MovementConfig` row; none authored means no pass. Capabilities raised by sheet modifiers now
  count as challenge capability sources, one action per approach from the strongest source.
  She is not stopped by ground held below her while in the air. Journeys: `test_moving_by_capability_journeys.py`,
  `test_holding_ground_journeys.py`, `test_crossing_a_wall_journeys.py`.
- **The battle map is the main view of a fight (#4670, slice 1 of #4651, ADR-4670) [BUILT &
  WIRED].** The combat map is now an SVG drawing, not a React Flow graph. Staff give a place a
  rectangle (`area_x/y/w/h`, in map squares) and a `MapTerrain` ground look (admin; both on
  `Position` and `BlueprintPosition`, copied when a blueprint is staged). A fighter stands on a
  square inside the place (`ObjectPosition.square_x/y`): a move can name a square, and
  `step_to_square` re-tiles inside the place she holds for free. A place with no area is drawn
  as a derived 3x2 box and takes no square. Squares are drawing only: hops, held ground, walls
  and reach still read places. The encounter payload carries `current_square` and
  `held_positions` (who holds each enemy-held place), and the scene payload carries persona
  squares. The map (`BattleMap`, `CombatMainMap`) sits in the wide column of the scene page and
  the game page for the whole fight; the rail keeps Your Turn, and GM for a GM. Outside a
  fight the scene map is still `SceneTacticalMap`. Journeys:
  `test_battle_map_drawing_journeys.py`. Not built: staff tools to draw areas on a canvas
  (areas are authored as numbers in admin).
- **Features and stunts (#4675, slice 3 of #4651, ADR-4675) [BUILT & WIRED].** Staff author a
  catalog of feature types in admin (art, a reach rule, and a challenge template) and attach them to
  blueprint places; staging copies them to the live places, and a GM can add or remove one mid-fight
  from the GM tab (`gm_attach_feature`, `gm_detach_feature`, `GET /api/areas/feature-types/`). A
  character standing in a place with a feature, and a capability that matches one of the
  template's approaches, sees "<Feature> to <Place>" in her move list and rolls it
  (`perform_stunt`, telnet `position/stunt`): clean or partial moves her, a miss leaves her where she
  is with the template's consequences applied, and every try spends one hop in a declaring round.
  Landing in held ground stops her. The map draws features in a layer under the tokens. NPCs do not
  use features and no prone condition is coded. Journeys: `test_features_and_stunts_journeys.py`.
  Not built: NPCs using features.
- **Reactions and area attacks (#4676, slice 4 of #4651, ADR-4676) [BUILT & WIRED].** A
  capability with a `reaction_reach` (or a Phase Step ward) made a character dodge NPC attacks
  automatically (since #5066: a source matching a dodging application, each technique dodge a
  cast of it, see below): the defense roll gets the dodge's strength as a bonus, and each
  reaction already made this round takes `reaction_difficulty_step` off the roll. The
  one-reaction-per-round cap is gone; guarding and catching count as reactions under the same
  step, and a guardian's repeat answer resolves a fresh Interpose challenge instance. While
  declaring she sets a dodge plan (`combat_dodge`; telnet `combat dodge`; Your Turn "If
  you're attacked this round"): dodge in place, land somewhere her reach covers, or not at
  all. Phase Step now lands on that plan, never on a place the game picks, and against an NPC
  attack its all-or-nothing cancel is the defense roll. `ThreatPoolEntry.covers_place` hits
  everyone in a place; a wound-up one is drawn on the map a round ahead and warns whoever stands
  there, and only leaving the place (on her turn or by a dodge landing outside it) escapes it.
  Journeys: `test_dodging_journeys.py`. Not built: NPCs dodging, and covering attacks that
  spread past one place.
- **A blink power dodges and moves (#5019, ADR-5019) [BUILT & WIRED].** A dodging capability
  whose way of moving is Blinks also moves its holder on her turn, straight to any place its
  dodge could land, past walls and enemies: one hop plus one dodge's cost in a fight, free
  outside, not a reaction. One technique granting that capability gives both uses. The move
  list offers "Blink to X (2 anima)"; telnet `position X` blinks where walking cannot reach.
  Journeys: `test_blinking_journeys.py`. Not built (owner ruling): NPCs blinking.
  Reworked by #5066 below: reach now follows each use's roll, and the free blink outside a
  fight is gone.
- **Movement powers through the four layers, each use a cast (#5066, ADR-5066) [BUILT &
  WIRED].** How she moves and whether she dodges now come from `Application` rows
  (`way_of_moving`, `dodges`, a nullable `target_property` for "anywhere she moves") matched
  against each capability source's properties (`source_matches_application`), not from the
  capability row: `CapabilityType.traversal`, `reaction_reach` and `reaction_cost_kind` are
  dropped (migration 0388; disposition empty in production). A technique's effect properties
  are its own `Technique.properties`, never its gift's resonances (the clash opposition reads
  them too); a major gift's `Substance.property` is also always carried by each of its techniques (#5125, derived on read, never ticked). So a `teleport` technique
  on any gift that grants `traversal` blinks and dodges by blinking, with no blink capability
  authored. Every use of a technique-granted movement power (each automatic dodge, a blink, a
  wall phased or climbed, a take-off) is a `use_technique` cast of that technique, in a fight
  or out of one (`use_movement_source`): its own anima through the deficit and Soulfray path,
  its own check, its power and the round's related pulls; the roll's strength is the dodge's
  bonus and sets how far she lands through one shared set of `MovementConfig` reach bands. Any
  other source costs physical fatigue in a fight. A new way of moving, Phases, crosses a wall
  whose challenge carries a Phase Through application's target. Her dodge settings
  (`dodge_settings`; telnet `combat dodgewith`, `combat dodgedefault`, `combat autopull`) pick
  the technique that answers her dodges (this fight, else her saved default), whether to keep
  dodging into Soulfray (asked on her turn by the Soulfray check-in; telnet `accept|decline
  dodgesoulfray`), and an automatic defensive pull. A thread pull may be declared on its own
  (`combat_pull`, telnet `combat pull`), lasts the round and boosts only the uses its threads
  relate to; every pulled thread now pays its tier's resonance and anima, the first included.
  Journeys: `test_dodging_journeys.py`, `test_blinking_journeys.py`,
  `test_moving_by_capability_journeys.py`, `test_pulls_for_the_round_journeys.py`.
- **3-PC party vs. a factory boss — the full break-bar/phase/enrage journey (#2095).**
  One `resolve_round`-driven test proves the whole boss-anatomy chain (#2016, ADR-0102)
  in order: solo attacks fully soaked while the guard is unbroken → a landed combo chips
  the break bar to 0 and opens a vulnerability window (soak bypassed) → crossing a
  phase's health trigger while still in that window transitions the boss and spawns its
  authored reinforcements → a later phase transition stamps an enraged
  `damage_multiplier` (proven via a real before/after NPC-damage comparison, not just a
  field read) → the break bar re-breaks in the final phase, opening a second window →
  the party finishes the boss off with `vulnerability_rounds_remaining > 0` still true at
  the kill. Also proves enemy-NPC condition application (`ThreatPoolEntry
  .conditions_applied` landing on the attacked PC — see the WIRED-UNPROVEN entry below
  for why that's now PROVEN, not the reverse "onto the boss" direction). Scenario
  composed by `BossFightScenarioFactory` (`world/combat/factories.py`); journey test:
  `src/integration_tests/test_boss_fight_journey.py`.
- **Boss-fight structure: diversity-weighted break accrual, lieutenant gate, pacing floor,
  break celebration (#2642, ADR-0160).** Extends #2016/#2095's break-bar anatomy so a boss
  fight reads as suppress-the-court → break-the-wall → the earned one-shot without anyone
  authoring acts. `BreakBarContribution` persists one row per qualifying feed (DAMAGE / COMBO
  / HOLD — a PC-side LOCK-clash win / DEBUFF — a new behavior-altering condition on the boss /
  SUPPRESSION — a reinforcing lieutenant newly suppressed), replacing the retired flat
  per-actor chip; `CombatOpponent.reinforces` (self-FK) marks a lieutenant, whose active
  presence proportionally slows depletion (never a hard block); `minimum_break_bar_threshold()`
  clamps a boss's authored threshold to the Soulfray staging depth so the anima → Soulfray →
  audere arc has room to play out; BOSS-tier opponents resist a decisive Parley calm by one
  success-level step; the break broadcasts a celebration naming every distinct contributor the room could see (#5618).
- **Wire the bestiary: GM spawn-from-CreatureTemplate (#3424).** The pre-authorable bestiary
  (`CreatureTemplate`/`CreaturePhaseTemplate`/`BreakBarConfig`, #2016) was `[BUILT, NOT
  WIRED]` — Django-admin-only, zero non-test callers of
  `spawn_from_creature_template`, even the #2095 boss-fight journey built its `BossPhase`
  rows via raw factories instead of the template path. Now GM-reachable: `SpawnCreatureAction`
  (key `spawn_creature`) mirrors `AddOpponentAction`'s shape (same encounter resolution +
  custody threading); telnet `encounter spawn <template name> [at <position>]`; web
  `CreatureTemplateViewSet` (`GET /api/combat/creature-templates/`, GM/staff-only, thin
  leak-safe payload — no phase/break-bar internals) feeds the `AddOpponentDialog`'s new "From
  Bestiary" tab. A GM prepping an encounter now instantiates an authored creature — phases and
  break bar cloned intact — instead of inventing a name+tier on the spot; the freehand
  formula-scaled path stays for genuine improv. Journey-tested at the registry-dispatch seam
  (`actions/tests/test_gm_combat_actions.py::SpawnCreatureActionTests
  .test_journey_authored_phases_and_break_bar_then_round_resolves`): spawn a template with
  authored phases + break bar via `action.run()` → cloned `BossPhase` rows + break-bar stamps
  on the opponent → a round resolves.
- **Primum on creatures and a slain foe's Harvest (#5125, ADR-5125) [BUILT & WIRED].** A kind
  of creature can carry Primum (`CreaturePrimum`, authored as an inline on `CreatureTemplate`),
  and a slain `CombatOpponent` of that kind can be harvested once in total
  (`CombatOpponent.primum_harvested_at` is the once-only stamp, written under lock so two
  harvesters give one harvest, even when the creature carries two substances). The combat
  opponent serializer carries `harvest_offers` (viewer-relative: only Primum the viewer's
  characters perceive, one row per character who can take it, built once per request by
  `CombatEncounterViewSet._harvest_offers_by_opponent`); the web combat opponent row shows a
  Harvest button on a slain foe, and telnet reaches the same action as `extract fire from
  elemental`. Several creatures of one substance in a room add up when a Magesight check reads the
  room's Primum; a lair against a creature takes the larger. A creature's Primum never feeds a
  cast: it matters only for sensing and harvesting. Conjuring in a fight is unchanged (an
  immediate act once a round). Detail: `docs/systems/magic.md` "Substances and Primum".
- **Combat offense standalone-cast flavor catalog (#1995).** A PHYSICAL technique's
  standalone cast (not a combat round) can pick a curated consequence-pool flavor
  ("Brutal"/"Precise") off the "Melee Attack" `ActionTemplate`, mirroring magic's
  #1320 catalog — see `docs/systems/magic.md`. Deliberately **not** wired into combat
  ROUND resolution, which never reads `ActionTemplate.consequence_pool` (ADR-0130).
- **Wind-as-mechanic combat consumer (#1555, ADR-0129).** The WIND exposure axis
  (`world.locations.services.felt_exposure`, `StatKey.WIND`, provider #1522) gets its combat
  reader: `wind_penalty(felt) -> int` (`world/combat/constants.py`) bands felt WIND —
  CALM (<15) → 0, BREEZY (15-39) → half a rank, WINDY (40-69) → one rank, GALE (70+) → two
  ranks, at the level of whoever rolls (#6099) — into a
  SCENE-sourced "Wind" `ModifierContribution`. Missile-classified attacks only: PC offense
  (`CombatTechniqueResolver._roll_check`) applies the penalty when the attacker's strongest
  equipped weapon is RANGED/THROWN (the same `_select_equipped_weapon` pick the damage path
  uses); melee/lance skip the `felt_exposure` lookup entirely. Symmetric NPC side
  (`resolve_npc_attack`) adds the same-magnitude positive bonus to the PC's defense roll when
  the attacking `ThreatPoolEntry.delivery` is MISSILE; flat `base_damage` entries with no
  defense roll are untouched. See `docs/systems/combat.md`, "Damage", for the
  rule.

- **Death & unconsciousness core slice (#2287, ADR-0131).** The survivability pipeline's
  content + player experience: the `survivability` seed cluster makes knockout/death actually
  fire in production (knockout/default-death/default-wound pools, Bleeding Out staged authoring,
  Unconscious capability-zeroing, foundational awareness/movement/limb_use CapabilityTypes —
  all previously test-factory-only, so combat could never KO or kill on a real DB); the wake
  arc (`attempt_wake` — per-round Endurance checks easing over time/healing, guaranteed-wake
  deadline, dreamside perception in the liminal dream room until #2290's dream realm); the
  death moment (condolence delivery + death-scene stamp); the ghost interlude
  (dead-action whitelist, scene/IC-day emit window); the retire off-ramp (player/staff/auto);
  and capped death-kudos. Unit/service-tier proven (vitals/actions suites); no combat journey
  test yet — a KO-to-wake / death-to-retire journey is fair game for the journeys list.

- **Healing rework: wound conditions wired + double-bounded HP mends (#2644, ADR-0161).**
  Closed the wound-tier's central audit gap: the permanent-wound pool now actually applies
  mechanical conditions (Lingering Ache / Crippling Wound / Bleeding Wound) instead of
  effect-free narrative labels. `WoundDetails` (renamed `Wound` by #5436) stamps mend-cap provenance
  (`damage_taken`/`health_mended_total`) on every applied wound; `mend_wound()` bounds any HP
  restoration to `NEVER_TO_FULL_FRACTION` (0.75) of the causing damage, and
  `TreatmentAttempt`'s partial UniqueConstraint caps each wound to one tending per healer,
  ever. Condition cleansing (dispel/severity-decay) stays unrestricted — only the HP mend is
  double-bounded. Unit/service-tier proven (vitals/conditions suites); no combat journey test
  yet — a wound→treat→attrition journey is fair game for the journeys list.
- **Healing depends on the technique (#4600, Part F of #4573; ADR-0156 addendum).** Each
  healing technique authors how far it may heal a wound on its treatment row
  (`TechniqueTreatment.mend_cap_fraction`, default 0.75). Staff set it in the Technique admin's
  treatment inline; the builder API accepts it on treatment rows, but the web builder form has
  no treatment editor yet. `NEVER_TO_FULL_FRACTION` is now the ceiling no fraction passes, and
  a mundane treatment (first aid: no technique, no resonance or anima cost, no bond) through the
  scene `treat` path heals at its own lower share, `FIRST_AID_MEND_FRACTION` (0.50, a tuning
  value); a magical treatment through `treat` keeps the ceiling. A wound's total never passes
  the highest fraction any healer used on it. Vow added-effect treatments carry the same field.
  Journeys: `test_mending_a_wound_journeys.py` (two healers' casts, and the admin inline) and
  `FirstAidOnAWound` (first aid and a magical tending through `treat`).
- **Fight healing: every point of fight damage lands in a wound a heal can mend (#5436,
  ADR-5436).** Previously a hit below the major-wound size left no wound, so most of a fight's
  damage could not be healed, a second blow of the same kind added to the first wound, and a
  heal mended the first matching one. Now a wound is its own record (`Wound`, was
  `WoundDetails`): each blow at or past the threshold is a major wound of its own, the rest of a
  character's damage in a fight round collects in that round's minor wound
  (`record_minor_damage`), and a heal names the wound it mends. The healable share of a wound is
  75 percent of its size, falling 5 points for each round since the end of the round after it
  landed, read from the wound's own fight and held at that fight's last round after it ends (the
  share never grows back, so the rest of a wound is healed in a scene afterwards). A minor wound
  of the current round heals next round. A cast with no wound named mends the open wound with
  the most left. The web fight screen lists the ally's wounds under the heal's target and sends
  `focused_wound_id`; the scene treat panel lists one row per wound and sends `target_wound_id`;
  `GET /api/vitals/wounds/?participant=<combat participant id>` reads the list; telnet has `wounds <name>`
  and `cast <technique> at <name> wound=<n>`, in a fight and in a scene cast. Journeys:
  `test_fight_wounds_journeys.py`. Still later work: natural healing of a wound outside a fight
  and a healer making it faster ("about a week might be right for most with help"), and a
  really serious wound keeping its record after it heals.
- **Aftermath digest (#3551).** `complete_encounter`'s last step delivers a private,
  per-participant summary of what the fight changed: a Narrator OUTCOME interaction
  (PERCEIVED_ONLY, pushed only to that character) plus a telnet `character.msg`, built
  by `build_aftermath_digest` (`world/combat/aftermath.py`) purely from rows the
  completion seam already wrote (aftermath `ConsequenceOutcome`, conditions still held,
  `LegendEntry`, `BeatCompletion`), never a new persisted row. ACTIVE, FLED
  and beaten participants get one; any other REMOVED does not, but an ABANDONED
  (GM force-end) encounter
  still delivers. Also on `ParticipantSerializer.aftermath` for the web client, gated
  to the owner, scene GM, or staff on a COMPLETED encounter, with a SECRET beat's line
  further gated to GM/staff. `SceneDetailPage`'s `lingeringEncounterId` keeps the combat
  rail mounted long enough for the player to read and dismiss it.

- **Authored technique / NPC-attack flavor in the round narration (#3554, ADR-0272):**
  `hit_narration` / `miss_narration` on `Technique` and `ThreatPoolEntry` head the Narrator
  OUTCOME line with the ledger still machine-appended; a GM's condition note broadcasts as
  a Narrator line and is readable by the bearer. Proven by
  `world.combat.tests.test_outcome_broadcast` and the condition journeys in
  `integration_tests.test_refereeing_the_table_journeys` (`MarkingAndClearingACondition`).

- **Companion fall surges the owner (#3575):** companion-backed ALLY opponent defeat emits
  CHARACTER_INCAPACITATED; owner surges once on a companion-targeted relationship
  (world/combat/tests/test_escalation_companion_fall.py).

- **Digging deep (#4738, slice 2 of #4727), journey-proven (`test_dig_deep_journeys`).**
  `combat digdeep` rolls the staff-authored `DUG_DEEP` tuning's check and raises the player's
  own intensity by the outcome's band, once a round, for configured fatigue or a free dig deep
  an ally's successful Rally granted. Inert until staff author the `DUG_DEEP` tuning and
  bands.
- **Surrendering control to Fury (#4738 part B), journey-proven
  (`test_surrendering_control_to_fury_journeys`).** A Fury tier is a preset amount of control
  surrendered for the rest of the engagement; the control roll's outcome picks the share
  (`FuryDegreeShare`) of the trade it buys (`StrainConfig.intensity_per_control_surrendered`,
  scaled by the anchor's cap). The trade lands on `CharacterEngagement`, and the cast it was
  declared with already channels it. Berserk tiers are chosen, never rolled into. Inert until
  staff set the rate and the share rows (Required content lists both). Still to come: the
  web/telnet surfaces in the new terms. Berserk now penalises flee/parley instead of refusing: they roll with the Berserk template's authored check modifiers (Required content `berserk-disengage-penalty`). Leaving the encounter used to be refused here; since #4802 it rolls the compulsion's resist check (next entry).
- **Involuntary control loss (#4802, ADR-4802), journey-proven
  (`test_losing_control_journeys`, `fuzz/test_compulsion_never_refuses`).** One mechanism with
  authored rows. A vulnerability condition carries `ControlLossTrigger` rows (moon pull, wound
  threshold, condition stage) whose bands apply Berserk, an engagement shift or a forced form;
  the moon is one such row, its constants moved into the database. A condition in an
  `alters_behavior` category carries a `Compulsion` (wants, resist check, forbidden actions with
  extra difficulty, resist bands). A compelled player character may declare anything: an attack
  rolls nothing, anything else rolls at the round lock, and a bad result replaces the action with
  an attack, a middling one applies a penalty. Leaving the encounter and changing form back roll
  too; the old refusals (`reject_leave_if_berserk`, the revert block for a compulsion) are gone.
  A failed leave or revert waits before the next try: the next round in a fight, the
  compulsion's `retry_wait_minutes` outside one. Once an ally talks the character down and the
  compulsion ends, they change back at once, even while a talked-down self's emergence
  condition still runs; a talked-down self Audere brought out holds her until an ally rallies
  her (out of combat or with the combat Rally maneuver) or she breaks free; and staff cannot author a band where a success lowers Control or a
  failure gains more Intensity than the Control it costs (#4887). An ally who can act and holds the steadying
  capability (`MovementConfig.steadying_capability`) can give a second roll, costing anima and
  a reaction, scaled by bond depth. Stage triggers fire however the stage is reached (severity,
  round tick, flow step); no trigger rolls for a character already compelled; a wound trigger
  skips a killing hit and a character who cannot act. Built: models and
  migrations `0332`/`0333`, `world/conditions/control_loss.py`, `world/combat/compulsion.py`,
  `SteadyPlanAction`, the encounter payload's `compulsion` and `steady_plan`, the
  `CompulsionBanner` and steady toggle in the combat panel, and the telnet `Against ...` line
  and `combat steady`. Still deferred (owner ruling): compulsion rolls outside combat and
  non-lethal fights against PCs; the out-of-combat NPC rampage stays. Forced forms exist only
  for the moon trigger (the lycan battle form is the one provisioning seam).
- **Rolled surges (#4737), journey-proven (`test_surge_rolls_journeys`,
  `test_taunt_targets_journeys`).** An NPC taunt entry surges a player character through a
  Composure roll with degrees (a better result surges more, the roll line reaches only that
  player, the room reads the generic line), a player's `combat taunt` of another sets the
  difficulty from the taunter's rating, a band's debuff condition lowers the next check,
  Rally surges the ally by the Rally roll (and inspires him) and again the next round, a
  bonded ally's wound surges in proportion through a real damage hit and the room trigger,
  and the round payload gives the roll to the surged player, a GM and staff and nobody else.
  Inert until staff author `SurgeTuning`/`SurgeDegreeBand` rows (and, for the hurt-ally
  surge, the flow and trigger definition rows); see `combat-build-history.md`.
- **One Taunt for a scene and a fight (#5328), journey-proven (`test_taunt_journeys`,
  `test_taunt_properties`).** `taunt` is one registry action: a scene request the target
  answers, or the round's declared maneuver (a taunter outside the fight joins it in one
  step). A landed taunt leaves the staff-designated Taunted (`SocialManeuverConfig.taunt_success_condition`),
  at the success level in a scene, at a Success against an opponent, or at the negated level
  when a fighter (or an NPC's authored taunt entry's target) fails Composure. A fight's taunt
  at a player character now reads her Taunting consent group. Inert until staff author Taunted,
  the Taunt row and the group (the Required content dashboard lists each); see `docs/adr/adr-5328-one-taunt-action-for-scenes-and-fights.md`.
- **Emotional conditions feed intensity (#4739, slice 3 of #4727), journey-proven
  (`test_emotional_condition_journeys`).** Each round opening, a player character whose
  conditions' current stages set `intensity_per_round` gains their sum as one
  `CONDITION_FED` surge (told "Anger · Intensity +2", the cause in the round payload for her
  alone); renaming the template changes nothing, and the surge tuning admin refuses a
  failed-roll band carrying a feeding condition. Inert until staff set the stage field.
- **Renaming a condition the game needs changes nothing (#4739), journey-proven
  (`test_renamed_rows_journeys`).** Audere, Audere Majora, Berserk, Bleeding Out, Plummeting
  and Surrounded (and Rally's check and condition) are found through config designations, not
  names: staff renamed each in the admin and the surge still took hold, the renamed rage still
  refused to flee, the rally still rolled and inspired, and the dashboard stayed clear. The
  combat panel's Audere strip reads `audere_state` from the server.
- **A companion's defeat resolves at the end of the fight (#3652, #1873 Decision
  4):** `resolve_companion_defeat` is now called at both completion seams -
  `complete_encounter` (`_resolve_companion_defeats`) and battle conclusion
  (`apply_companion_battle_outcome`, `world/companions/battle_wiring.py`). At
  EXTREME/LETHAL risk it draws from the authored `companion_defeat`
  `ConsequencePool` (staff-tunable in admin, seeded for a fresh database by
  `world.seeds.clusters._seed_companions`) between recovering untouched, the new
  **Savaged** condition (blocks `companion fight`/`companion deploy` for 72 IC
  hours, then self-expires), or `release_companion`. A death is narrated
  publicly in the scene and named in the owner's private aftermath digest
  (`AftermathDigest.companions_lost`). Proven by
  `integration_tests/test_a_companion_in_the_fight_journeys.py` (`WhatADefeatCosts`)
  and `world/companions/tests/test_defeat_consequences.py`.

- **Players can mark a target (#4603, first half of Part E of #4573):** `combat mark <opp>` and
  the web opponent menu's "Mark" lay a `CombatMark` for the round without using the round's
  action; every reader of the encounter sees "Marked by `<name>`" on the opponent, and a
  covenant-mate's vow perk that reads `TARGET_IS_MARKED_BY_ALLY` now applies to rolls against
  it. Proven by `src/integration_tests/test_leading_the_fight_journeys.py`. **Known gaps:** no
  technique places a mark (out of scope by spec); a technique's own morale effect is #4619.

- **Conditions that react when someone is struck (#4584, ADR-4584-A):** a condition can now
  be a provoke (`forces_attack_on_source`: the NPC attacks only the condition's source, from the
  round after it lands, an engagement lock wins), a standing guard (`source_guards_bearer`: the
  source interposes for the bearer on every hit without declaring, spending her one reaction and
  the hit's answer budget and paying interpose fatigue at very low effort, while still taking her
  own turn; this revisits ADR-0161 for guards only), a grace (`prevents_knockout`: stops one
  knockout on a PC), and a strike-back ward (`retaliation_damage` / `retaliation_damage_type` /
  `retaliation_condition`: answers an NPC that hits a PC bearer, read directly at
  `Blow`, counted as duel interference and probing). `UNTIL_USED` conditions
  now end by use: a blessing's term after the real roll it fed (all roll sites and a resumed
  paused resolution, never a preview), a ward after a successful fire, a seeded marker once its
  flow has run. Proven by `src/integration_tests/test_holding_the_line_journeys.py`. **Known
  gaps:** strike-back, guard
  and provoke read PC bearers/wards and NPC attackers only (no strike-back ward on an NPC or
  summon, no standing guard of an ALLY summon); staff author strike-back as a plain condition,
  there is no seeded strike-back content to load.

- **Reactive conditions tell the room when they fire (#4587):** a strike back, a standing
  guard stepping in, a provoked foe turning, a grace holding and a once-only condition being
  spent each tell the fight's room a line staff author on the condition template
  (`retaliation_narration`, `guard_narration`, `provoke_narration`, `grace_narration`,
  `spent_narration`, with `{bearer}`, `{source}`, `{attacker}` filled with presented persona
  names), else a plain system line. A hidden condition, a concealed bearer or source, and a
  moment outside a fight go only to the bearer and the source. Proven by
  `src/integration_tests/test_reactive_moment_narration_journeys.py`. **Known gaps:** a failed
  guard roll and a declined guard are still silent to the room; no seeded lines (staff author
  each in the Reactive narration fieldset of the condition template admin).

- **A technique shakes enemy morale by its own amount (#4619, ADR-4619-A; slice 5 of #4573,
  the mark half is #4603):** a technique can carry one morale row (`TechniqueMoraleEffect`:
  a base, a share of the cast's power, a step per extra success level, and a minimum success
  level). After the cast's damage and conditions, each enemy it resolves on loses that much
  morale; allies, summons on the party's side, charmed enemies, fled and defeated opponents
  are skipped, a mindless tier takes its configured share, and a cast a ward bounces shakes
  nobody. A broken enemy flees on the next round. Staff author it inline on the Technique
  admin page; the builder and draft workbench carry it, and a morale-only technique is
  aimed at an enemy. Proven by `src/integration_tests/test_shaking_morale_journeys.py`.
  **Known gaps:** no narrated line for a technique's morale shift (players see only the
  opponent's state chip); no vow added effect can carry morale; the power valuation formula
  and the builder price (per point, like damage) are estimates awaiting tuning.

- **Thrown and enchanted Strikes; armor by damage type (#5026) SHIPPED:** a one-handed
  weapon staff mark "Can also be thrown" is offered twice on the Strike picker, to slash and
  to throw; a throw rolls Thrown Combat, reaches the whole room and deals the catalog's
  "Strike: thrown damage" share (75 percent to start), and the weapon stays in hand. A weapon
  technique is cast into a Strike from the "Enchant with" row (telnet `strike <opp> with
  <weapon> [thrown] using <technique> [soulfray]`): it is paid on every attack, hit or miss,
  through the cast's own cost, never refused for lack of anima; its own technique roll sets a
  to-hit line (its "Strike to-hit size") and its own typed damage part, while the hit roll
  stays on the strike skill. Each damage part meets only the armor that covers its type, and
  its own resistance or weakness. Worn armor stops Physical unless its template lists more
  types ("Also protects against"); an ordinary NPC's soak stops Physical only; a boss's or
  Hero Killer's soak is a wall against every type, broken only by probing, combos and the
  break bar; covenant protection covers every type. Proven by
  `src/integration_tests/test_thrown_and_enchanted_strike_journeys.py`. **Known gaps:** a
  Charge and a joust still carry a weapon technique on their own (their own mounted
  maneuvers; a waiting strike refuses one), and a compelled rage attack may pick one; the
  technique roll's conditions land only when the blow lands.

- **Any character can Strike with no technique (#4858, slice 1 of #4844):** `strike <opp>
  [with <weapon>]`, `combat strike`, and the web Your Turn "Strike" control (opponent plus a
  weapon pick naming each weapon's gear kind and strike skill) declare a Strike with an
  equipped weapon or bare hands. The hit roll uses the attack check for the weapon's kind
  (production's Melee, Ranged, Thrown or Unarmed Attack: its strike skill and the weapon's
  stat); a landed Strike's damage
  roll scales the weapon's damage and never deals less than the Strike's base damage; bare
  hands deal the bare-hands damage; a vow on "Strike: base damage" adds to every landed
  Strike. The Last Outcome card shows the hit roll then the damage roll as rows (skill and
  rating, stat, intensity, weapon and quality, "Hit, good" / "11 damage"); the striker's telnet
  hears it in the second person, the room in the third. A miss (Strike or
  technique) raises intensity, and intensity adds to every hit roll. Proven by
  `src/integration_tests/test_strike_journeys.py` and the `StrikeControl` / `CombatTurnPanel`
  Vitest suites. **Combat style on the roll (#4884, slice 2) SHIPPED:** the style skill adds
  to the Strike, technique hit and PC defense rolls while the weapon, worn armor and held vows
  are the style's, a Strike hits with the style's hit stat, and the Strike breakdown shows the
  style skill or strikes it through with the reason (`test_combat_style_journeys.py`). The
  PC defense roll against an NPC blow is recorded on the NPC action's Narrator interaction
  and shown to the defender as "Defense against <attacker>" with the defense skill, the style
  skill or its lapse, and "Armor, N% effective".
  **Natural weapons (#4898, slice 4) SHIPPED:** a gift names an Unarmed item template
  (`Gift.natural_weapon_template`); gaining the gift (creation finalize, a species, path,
  training or role grant) makes and equips it once at the skin layer; every removal path
  refuses it ("That is part of the body and cannot be removed."); it is a Strike weapon
  before bare hands on Unarmed Attack with its own damage, takes facets like any piece, and
  covers no skin (`test_natural_weapons_journeys.py`).
  **Style in creation and the Sphinx (#4921, slice 5) SHIPPED:** the Gift stage lists the
  styles the Tradition teaches with how each attacks and defends (never its vows), the
  player chooses one and trains its skill from the Tradition's pool (the only style skill on
  the training list; no magic skill picker offers one), finalize writes the style and the
  skill value, a Tradition with no style skips the step, and the Sphinx's verdict says
  whether the style suits the vow on the endpoint and the `sphinx` verb
  (`test_style_in_creation_journeys.py`).
  **Vow tables retired (#4975, slice 3) SHIPPED:** `CovenantRoleDefenseProfile` and
  `GearArchetypeCompatibility` are dropped (data migration 0365 moved every row onto a
  placeholder combat style for staff to fill out; 0366 dropped the tables). A character's
  defense style and armor share come from their style only (no style: no defense style, all
  armor counts), and gear compatibility reads the style's weapon and armor kinds plus the held
  vow; clothing and jewelry always fit (ADR-4975). Not built: a cap on how much mitigation
  worn sources give per style.
  **Known gaps (later #4844 slices):** production has no
  Thrown Attack or Unarmed Attack check type, so a thrown or bare-handed Strike is refused with
  a plain message until staff author them (Required content `strike-check-types`); the
  breakdown's skill rating is read when shown, not stored with the roll; a Strike's damage roll
  takes no modifiers and no opponent-property damage bonus.

## WIRED-UNPROVEN (treat as not-done — write the journey test, fix what it exposes)

- Thread-pull final outcome in combat. (Combo full journey proven in #2017; enemy-NPC
  condition application — the other half of this bullet's old wording — is now proven
  by the #2095 boss-fight journey above: `ThreatPoolEntry.conditions_applied` lands the
  condition on the attacked PC, never on the attacking NPC/boss itself.)
- **Guardian-reaction surfaces beyond the two #2207 journey tests above.** Wired but
  not journey-proven: the technique-guardian BLINK flavor's clean-success ward
  relocation (`force_move_to_position` to the guardian's own position —
  `_try_technique_interpose`); the ALLY-opponent guard path
  (`_try_interpose_for_opponent` in `apply_damage_to_opponent`, shielding a
  summon — ANY-ALLY declarations only, no named-ally FK to a `CombatOpponent`
  yet); telnet `combat interpose [ally] with <technique>` (parses correctly per
  unit coverage, but no end-to-end telnet journey test); and the web Guard panel
  (`YourTurn`'s ward + technique selects) — typechecked/linted, no e2e run
  (Playwright is blocked in this devcontainer for every spec, not specific to
  this feature).
- **Web maneuver reachability closed for the last orphaned/absent verbs (#3381).**
  Rally/Demoralize/Taunt/Parley had dedicated `CombatEncounterViewSet` REST actions
  (rally, demoralize, taunt, parley — `world/combat/views.py`) with no frontend caller;
  Succor/Charge/Joust/duel-Withdraw had no REST action at all (registry-only, reachable
  only via a bespoke `registryRef` dispatch that nothing built). All six are now wired
  through the existing generic registry-dispatch seam (`useDispatchPlayerAction`/
  `registryRef`), not the dedicated REST actions (which stay in place, untouched, per the
  issue's Decision 2 — removing them is a deferred, separately-scoped follow-up). New
  surfaces: an opponent click-menu on `CombatantsList` (Taunt/Demoralize/Parley, a Radix
  `DropdownMenu` mirroring `PersonaContextMenu`'s pattern); Rally/Succor ally pickers and a
  "Mounted Maneuvers" mini-panel in `YourTurn`; and a site-wide `DuelWithdrawNotifier`
  (mounted alongside `DuelChallengeNotifier`, not embedded in the combat rail — a
  `DuelChallenge` has no `CombatEncounter` until accepted, so the rail never renders in the
  window a withdraw affordance needs to cover). Typechecked/linted + Vitest component
  coverage (`CombatantsList.test.tsx`, `YourTurn.test.tsx`,
  `DuelWithdrawNotifier.test.tsx`); no e2e run (Playwright is blocked in this devcontainer).

## The combat gaps that define MVP (see the ledger's DO pillar)

- **Effect palette** — SHIPPED (#1584: summon, reflect, incorporeal, sink, telekinesis, teleport,
  obstacle, force-field; combat position-targeting #2206; ally/party ward variants #2208; Rampart
  living barriers #2209). The
  three position-consuming effects (telekinesis/teleport/obstacle → Force Grip/Phase Jump/Barricade)
  have real runtime destination selection for combat (#2206) — the non-combat web cast path still
  lacks a position picker. Remaining per-effect follow-ups live in the capability ledger, not here.
- **Charm / switch-sides an enemy NPC** - SHIPPED (#4091, ADR-4091, 2026-10-03): the disposition
  layer (#1590/#1591, ADR-0058) that made an enemy sit a fight out is now a real NPC-versus-NPC
  fighter. A charmed enemy attacks the party's other enemies; a turned enemy attacks its own
  former side; allegiance is derived on read from `ConditionTemplate.sets_allegiance`, never a
  stored flip and never a name match. Winning every remaining enemy over (charmed, turned, or
  calmed, or negotiated/parleyed down) ends the encounter as an ordinary `VICTORY`, priced on the
  same (outcome, risk) axes as a fought one. After the fight a charm can be settled, broken by a
  blow, bound or taken into service, sent away, or left to lapse quietly. See
  `docs/systems/combat.md` (Allegiance), `docs/systems/conditions.md` and
  `src/world/combat/AGENT_GLOSSARY.md`'s Allegiance entries.
- **Why NPCs fight / standoffs, slice 1** - SHIPPED (#4145, umbrella #4121, ADR-4145-A and B,
  2026-10-04): creature templates carry drives, a cause (Predation) and regard rules; a mission
  ENCOUNTER option can open as a standoff, where the party reads each group, presses it with
  approaches that hit its drives, and names terms (pass, clear off, turn, toll) that settle it
  without a round. Settling every group completes the encounter as an ordinary VICTORY routed
  on the weakest terms. Predation breaks the standoff when the party does not outweigh the
  group. Scene, combat and standoff social checks now share one difficulty function (parley now
  warms its target; scene NPCs with no resist effort resist passively). Web `StandoffCard`,
  telnet `standoff`. What is not built yet is listed under "Later slices" in
  `docs/systems/standoffs.md`.
- **A fight ends on a legend beat** - SHIPPED (#5849): a covenant's fight linked to a beat that
  awards legend ends, completes the beat and pays those who fought, priced by the fight. A world
  story's fight ends without the legend. Who is credited is in `docs/systems/stories.md`.
- **Standoffs in GM-run scenes, slice 1 of #4121** - SHIPPED (#4354, ADR-4354-A, 2026-10-14):
  a story beat's opponent lines can open a standoff; in a scene a GM is running, a cause that
  fires becomes a GM prompt (Confirm, Hold for one action, Override with a reason) instead of
  starting the fight, while players keep acting; the GM sees every group's profile, faction
  rule matches, force and morale in a GM standoff panel and can shake or steady a group one
  morale state with a reason; onlookers get a public summary. New cause Orders (fires on a
  botched press or terms, or when outmatched). Regard rules are now faction rules and sparks
  are angles. Cause glosses are authored rows; creatures are authored on the Standoff Profile
  Builder. A terms-settled standoff grades its story beat on the weakest terms. Slices 2 to 5
  are listed in `docs/systems/standoffs.md`.
- **Standoffs slice 2: placement edits and inherited faction rules** - SHIPPED (#4361,
  ADR-4361-A): a beat's or mission option's opponent line can change its creature's cause,
  margin and affiliation, raise, lower, remove or add drives, and switch off inherited faction
  rules, from the GM beat dialog, the mission studio or the staff Placement page; the result
  is stamped on each opponent at spawn, so the template is no longer read live. Faction rules
  can belong to an organization or a society and are inherited through a creature's
  affiliation (most specific wins). New predicate leaves test reputation "at most" a tier and
  visible association (membership now or recently, exile, kinship, steady work; never
  covert). The Faction Rules page lets staff test a character and see why each rule matched.
  Slices 3 to 5 remain (named NPCs and language; Hunger, Hatred, Territory and the broken
  hold; player-character profiles).
- **Standoffs slice 3: named NPCs and the language gate** - SHIPPED (#4373, ADR-4373-A): a
  named NPC (a persona the story already uses) can stand as an opponent from a beat line, the
  GM's Add Opponent or telnet `encounter addnamed`, and is its own standoff group: read,
  pressed and settled by name, with drives from its persona's properties and its NPC regard
  for the acting character easing or hardening presses and terms (the player sees the
  direction, the GM the value). Approaches can be marked verbal and creature templates given a
  language; a verbal approach or terms against a group that shares no language with the actor
  is listed with the reason and refused, and Read stays open. Slices 4 and 5 remain (Hunger,
  Hatred, Territory and the broken hold; player-character profiles).
- **Standoffs slice 4: Hunger, Hatred, Territory and the broken hold** - SHIPPED (#4415,
  ADR-4415-A): every party action in a standoff moves each group's clock. A Hunger crowd's
  margin widens with every action nobody feeds them; a Territory group warns the room one
  action before its patience runs out, then fires; a Hatred group fires only on a character
  matching a faction rule that provokes it, whatever the force, until its morale breaks.
  Faction rules now carry a cause effect (none, suppress or provoke; the old suppress switch
  carried across). When a Calm or Charmed hold on an NPC ends while its encounter runs, its
  cause is asked again: a paid-off or fed group, or one the party outweighs, leaves; one whose
  reason still holds goes back into the standoff and fires (a GM proposal in a GM-run scene),
  or fights on once the fight has begun. The GM sees each clock; the config page previews the
  numbers. Slice 5 followed (#4441, player-character profiles).
- **Standoffs slice 5: player characters opt in** - SHIPPED (#4441, ADR-4441-A): a player gives
  their own character drives and a cause, picked from the same catalogs creatures use (no free
  text), and opts in to being read and pressed by other player characters. Only an opted-in
  player character becomes a standoff group when a GM stands them as an opponent, and read,
  press and terms refuse one that has not opted in, or the character acting on itself. The
  pressing player still rolls; the target's drives and cause only set the grade. The profile
  is locked while the character stands in a standoff. Web: a panel on the sheet's Growth tab;
  telnet `standoff profile`. This completes the #4121 slice cut.
- **Standoffs: how you settle a fight shapes your resonance and your name** - SHIPPED (#4323,
  ADR-4323): only the terms that settle the last group pay, so a long press cannot be farmed.
  The roll's result tier picks a staff-authored row (`StandoffEndingAward`) that names the
  dramatic moment the ending counts as, so the character's own resonance and renown grow by the
  result, and a witnessed ending also writes a legend deed carrying the terms' archetypes, which
  the faction rules that read a deed's archetype then see. The same ending is a social act fed
  to the kindling path, so a resonance another character's press kindled earns too. The room
  reads one credit line; the resonance that grew is told to the actor alone. Two characters
  one account plays pay each other nothing. Not built: a
  GM confirming the pay in a GM-run standoff; `StandoffApproach.archetypes` stays unread.
- **Spectacle breaks morale** - SHIPPED (#4147, ADR-4147, 2026-10-05): an earned display
  shakes the enemies who witness it. Audere entry, an ultimate, a Crossing, a critical
  technique (intensity and success level thresholds) and a devastating action (one action
  removing a share of the enemy side's health) each take a hit off every witness's morale,
  scaled by the caster's level against the opponent's (Audere adds its check level bonus),
  once per caster and move, with allied NPCs regaining a share. Ultimates never fail their
  roll or mishap. Audere and Audere Majora add effective levels to every check. A faltering
  or broken group is easier to bargain with, and a standoff gains a display of power press
  that casts a technique as its check. Opponent morale state (not the numbers) is public in
  the combat view and the web cards. Staff tune `SpectacleConfig` and author
  `SpectacleReactionLine` rows (a REQUIRED content entry). The scene-cast path does not floor
  ultimates (see `docs/systems/magic.md`). Boss morale reuses the existing morale model.
- **Settle round-based effects after combat** - SHIPPED (#4120, ADR-4120, 2026-10-04): ROUNDS
  conditions that outlive a fight convert to a real-time expiry at cleanup, tick as slow
  non-lethal clamped damage (minutes per round), and a lapsing charm warns its PC charmer then
  auto-rolls the break check; a failed check never makes an NPC attack (#4121 owns that). Acute
  perils are unchanged. See `docs/systems/conditions.md`.
- **Negotiate / parley** an NPC down (built pre-#4091, #1590/#1591, ADR-0058); **dispel** a
  condition remains open.
- **Companions / pets / summons** with breath weapons & ordered abilities.
- **Roles grant techniques** — SHIPPED (#2022 via #2106/#2109, 2026-07-09): `CovenantRoleGiftGrant`
  + `_grant_role_gifts_and_techniques` on engage, revoked on disengage (`role_source`-stamped rows
  only); granted techniques resolve through the ordinary cast pipeline. Stale "MVP gap" listing
  corrected 2026-08-26.
- **War / battle system** — spine landed (#1592): `Battle` (1:1 Scene extension),
  abstract unit attrition + VP accumulation, `BattleRoundContext` seam, GM + player REGISTRY
  actions, `CmdBattle` telnet namespace, E2E `test_battle_telnet_e2e.py`. Peril/rescue +
  AFK override shipped (#1733). Resources/units/terrain/tactics + type-matchups shipped
  (#1711). Command hierarchy + the Champion shipped (#1710). Campaign-stakes propagation
  (battle outcome → Story beat resolution) shipped (#1785); win-gated Legend (battle
  outcome → `societies.LegendEntry`, a separate `world.battles.legend_wiring` seam —
  25/12 decisive/marginal victory event for the winning side, 15-value standout deeds
  for either side) shipped (#2184, ADR-0122). Battle-flow actions (rout/rally/repel/hold, second
  BattleUnit.morale resource, BattlePlace.controlled_by objective) shipped (#1712). Siege
  warfare: Fortification objectives + BREACH/FORTIFY + persistent
  Building.fortification_level investment (#1713). Naval-ship vertical slice shipped
  (#1714): `BattleVehicle` (unit+place pair), REPOSITION declaration gated on vehicle
  commander, overlap-gated cross-vehicle targeting (`places_overlap` — the boarding
  gate), hull-breach/living-mount-defeat ejection + drowning/falling hazard. The
  persistent half shipped (#1832, ADR-0086): `ShipDetails` (a per-kind `Building`
  extension — hull IS `fortification_level`) with commission/upgrade/repair Projects
  and ship-as-sanctum bonuses, `materialize_ship_as_battle_vehicle` snapshotting into
  #1714's `BattleVehicle` for one `Battle`, and a battle-conclusion hook
  (`apply_ship_battle_outcome`) writing `needs_repair` back onto the persistent ship
  when its hull is breached — see [ships.md](../systems/ships.md). Airship/
  dragon/kraken remain data variants (`VehicleKind`) pending their own end-to-end
  pass — no dedicated content or persistent-ship equivalent yet. REPOSITION's
  movement resolution and telnet subcommand both shipped with #2007 (the
  resolution logic had actually been built since #1714 — only the
  Action-layer/telnet wiring was missing).
  Live strategic battle map shipped (#2009): read-only REST aggregate
  (`GET /api/battles/`, `GET /api/battles/<pk>/`, scene-visibility-gated) + a
  slim `BATTLE_STATE` WS ping (`{battle_id, round_number}`, sent post-commit
  on round transitions/conclusion) driving a React Flow map page at
  `/scenes/:id/battle` — see [battles.md](../systems/battles.md#web-surface-2009).
  Deferred: a post-conclusion battle writeup page (#1735), which should reuse
  `BattleDetailSerializer`'s aggregate shape rather than authoring a second one.
  GM battle staging shipped (#2010, ADR-0111): the setup layer had **no** mutation
  path at all before this (a Battle could only exist via admin/tests/factories). A
  JUNIOR-trust GM now stands one up from an admin-authored catalog —
  `BattleMapBlueprint`/`BlueprintBattlePlace`/`BlueprintFortification` and
  `BattleUnitTemplate`/`BattleUnitTemplateCapability` — via `create_battle` /
  `stage_battle_map` / `spawn_battle_units` / `enlist_battle_participant` /
  `browse_battle_catalog` (`world.battles.staging`), the `battle create/stage/spawn/
  enlist/maps/units` telnet subverbs, a read-only catalog REST API
  (`world.gm.permissions.HasGMTrust`, new JUNIOR-tier DRF permission class), and a
  minimal `StagingPanel` on the `/scenes/:id/battle` map page. A starter catalog (2
  blueprints, 3 unit templates) ships via the "battles" seed cluster — see
  [battles.md](../systems/battles.md#staging-2010).
  Battle movement shipped (#2007): `BattleActionKind.MOVE` — self-move,
  commander-ordered unit move (reuses #1710's command-tier gate), and withdrawal —
  moves a `BattleParticipant`/`BattleUnit` between existing fronts via multi-round,
  MOVEMENT-capability-bounded transit; `BattlePlace.movement_cost` consumed for the
  first time as check-difficulty. `WITHDRAWN` (`BattleParticipantStatus`) wired for
  the first time. Web click-to-move on the #2009 strategic map deferred — not yet
  scoped.
  Fleet/swarm math shipped (#1841): `BattleUnit.individual_count` (a #1794 data
  point, previously inert) now drives a banded flat check penalty against the swarm
  (`swarm_strike_modifier`, negative like ELITE quality — numbers resist breaking)
  folded into the modifier stack, plus proportional body
  loss off `individual_count` on STRIKE/ROUT attrition (`_apply_swarm_losses`) —
  see [battles.md](../systems/battles.md#swarm-math-1841) and ADR-0123. Capital
  ships (#1714/#1832) stay on their own per-hull Fortification track — swarm math
  is for hordes/packs/flocks, not vessels.
- Mounts / charging shipped at personal scale (#1843): mount/dismount riding
  companions (`world.companions.services.mount_companion`/`dismount_companion`,
  a seeded verb-gating "Mounted" condition, no passive bonuses), `CombatManeuver
  .CHARGE` (force-move onto a distant opponent then attack, with flat
  check/damage bonuses doubled for a `GearArchetype.LANCE`), and `CombatManeuver
  .JOUST` (2-participant DUEL-only mounted lance pass, graded by opposed
  success_level margin into unhorse/lesser-hit/tie bands). Both maneuvers had no REST
  action and no frontend caller until #3381 — `get_player_actions` excludes bare registry
  actions by design, so they were reachable only via a bespoke frontend `registryRef`
  dispatch, which didn't exist. Closed by #3381: `YourTurn`'s "Mounted Maneuvers"
  mini-panel (gated on the viewer's own `Mounted` condition; Joust additionally gated on
  `encounter_type === 'duel'`) dispatches `combat_charge`/`combat_joust` through the
  generic registry seam — no client-side Mounted+Lance+reach re-validation, a rejected
  declaration surfaces the backend's own message inline. Flying, and any
  battle-scale (war) mounted/cavalry mechanics, remain P2/unscoped. Ranged /
  archery enforcement shipped (#2011): REACH_N multi-hop reach, offensive-only elevation bonus, attack-cover via PositionShelter.applies_to_attacks.

## Reserved term: "clash"

"Clash" is reserved for the shipped opposed-magic contest (two combatants pouring anima to overpower
each other). Do **not** reuse the word for any other concept (models, vars, docs). For
opposing-affinity / environmental rejection use "backfire" / "rejection" / "dissonance".

## Design principles (condensed; ADRs hold the why)

- Players vs. the Bad Guys — **no PvP killing** (ADR-0023); asymmetrical PvE, NPCs have no sheets (ADR-0038).
- One round framework, three modes (ADR-0002); one focused + up to two secondary actions, and a PC
  never acts twice in a round: no haste, extra actions or follow-up hits (ADR-0003);
  tempo is action-driven, AFK-safe (ADR-0004).
- **Enforced** impossible to solo — combos and covenant roles are fundamental; built for heroic team-up
  arcs that climax in Audere Majora. Enforced by the boss break bar (#2016, ADR-0102): a secondary
  health pool damaged only by team play (combos + distinct-PC distinct-effect-type hits).
  The combo invariant (#2051, ADR-0107) hard-blocks <2-slot combos at save time and runtime;
  BOSS-tier opponents with legend-paying aftermath require an authored `wall_breaker_combo` FK.
  **Vows as combat roles** (#2022, ADR-0108, re-scoped by ADR-0149): a character's engaged
  `CovenantRole` drives combat power through a four-layer model. **Layer 1** (#2529, shipped):
  the role is a SWORD/SHIELD/CROWN weighted blend, not a single archetype pick, driving an
  always-on baseline cast power term plus **stat power** scaling with the COVENANT_ROLE thread
  level (`VowStatScaling`, unchanged); role-granted **specialized techniques** that resolve
  are unaffected. **Layer 2** (#2443, shipped): per-vow technique specialty —
  `CovenantRoleTechniqueSpecialty` rewards casts matching a role's specialized
  `TechniqueFunction`s (a shared, code-defined vocabulary also consumed by Layer 4) via the
  always-on `covenant_role_specialty_power_term`; unlike the blend anchor-only
  rule, sub-role rows ADD to the parent's. **Layer 3** (#2533, shipped): each engaged vow
  authors a `DefenseStyle` (GEAR_SOAK/EVASION/BARRIER) plus a
  `CovenantRoleDefenseProfile.gear_additive_tenths` fraction — `gear_additive_fraction(character)`
  (MAX fraction across engaged roles) scales the compatible bucket in
  `armor_soak._worn_soak`, once, so a vow whose defense style isn't gear can dial down how
  much armor stacks on top of it (#4975 moved both onto the character's `CombatStyle`: its
  defense style and `armor_share_tenths` scale all worn armor, and the profile table and
  `gear_additive_fraction` are gone, ADR-4975). `VowGearScaling` (the never-seeded per-archetype gear
  multiplier short-circuited to 0 by #2529) is removed — subsumed by the single authored
  fraction. **Layer 4** (#2536, ADR-0151/0152/0153, all three slices shipped — Layer 4, and the
  four-layer model, is now complete): the deterministic-situational-perk machinery — "the point
  of vows", consuming the same `TechniqueFunction` vocabulary Layer 2 introduced; its first perk
  set must give every `DefenseStyle` a distinct shine-situation per the 2026-07-20 niche ruling.
  Slice 1: a code-defined `Situation` library + evaluator registry (`world.covenants.perks`),
  the `VowSituationalPerk`/`VowSituationalPerkSituation`/`VowSituationalPerkRung` authoring
  models (beneficiary SELF/COVENANT_ALLIES/WHOLE_GROUP, no negative magnitudes —
  structural), `POWER_BONUS` (`vow_situational_power_term`) and `CHECK_BONUS`
  (`perform_check`'s `situation_ctx`) delivery, and the dual-dispatch presentation
  contract (a firing perk announces as a loud line in BOTH the web client and bare
  telnet — WS interaction payload + a direct `location.msg_contents()` text companion). Slice 2:
  `TIER_FLOOR`/`BOTCH_IMMUNITY` outcome guarantees — a character can't botch at their
  specialization; absolute, never thread-scaled. Slice 3: three `VowSituationalPerk` scope
  columns (mission/battle-action-kind) narrowing WHEN a fired perk applies; `situation_ctx`
  threaded into every mission check and Battle warfare roll; five new `Situation` values
  (`CHAMPION_DUEL`, `COMBAT_OPENED_FROM_PARLEY`, `AMBUSH_UNDERWAY`, `ALLY_INTERCEPTED_FOR_ME`,
  `ATTACKER_AFFINITY`); the defense-side seam (`resolve_npc_attack` threads `SituationContext
  .attacker`, making perks live on defense rolls for the first time); and dormant-vow messaging
  (ruling 2's "loud OFF state" — a disengaged vow that would have answered announces so,
  holder-only, never the room). #2623 (ADR-0154) follow-up parameterizes the situation library:
  `SituationRequirementMixin`'s four typed columns (`threshold_percent`/`count_threshold`/
  `affinity`/`origin_side`) on both `VowSituationalPerkSituation` and `VowSituationalPerkRung`,
  a per-situation `SITUATION_PARAM_SPECS` allowed/required contract, `ATTACKER_AFFINITY`
  authorable against any affinity row (was Abyssal-only), and
  `CombatEncounter.initiated_by_pc_side` recording who sprang a fight for `origin_side`-gated
  ambush/parley perks. #2646 follow-up adds a 15th situation, `ON_CHOSEN_GROUND` — "the fight
  was won yesterday": `CombatEncounter.on_chosen_ground` is stamped at CREATE time in the three
  PC-vs-NPC encounter-creation seams whenever the encounter's room holds a
  `room_features.PreparedGround` (one active per character) whose preparer is physically
  present; a ground gets prepared as a RIDER — no new player verb — on an out-of-combat
  standalone cast of a PERCEPTION-tagged technique by a character holding an engaged covenant
  role flagged `prepares_ground`. When the vow dims (#2051), the engaged flag drops and every
  layer's contribution returns to 0 — which is why soloing legend content is lethal.
  **The damage identity** (#2643, ADR-0158, shipped): team damage = Strike's bases
  (execute-scaled) × Uplift's team-wide % × Undermine's enemy-side % (lore repo
  `design/covenant-vows-consolidated.md` §5). Built the two percent lanes' shared
  bound (a flat cap on the SUMMED contribution, never a second multiplicative
  stage — the EQ2 lane guard), Uplift's per-target-level pricing, vow-keyed
  diminishing returns on `ConditionInstance.source_vow` (100/50/25/25%... within
  one vow, full stacking across vows — rewarding the SAME multi-vow-engagement
  incentive the four-layer power-term model already teaches), and a smooth
  pre-hit-health execute ramp (`AbstractDamageProfile
  .execute_missing_health_multiplier`). See `docs/systems/magic.md`'s "The Damage
  Identity" section for the full composition.
- Magic is predominant; relationship bonuses matter; **difficulty scales on party size + average level
  only** (ADR-0037); combat merits Legend, never XP (ADR-0036).

## Deeper detail & history

- Capability tiers + MVP slate: [`player-capability-ledger.md`](player-capability-ledger.md)
- Build history (the old combat.md): [`combat-build-history.md`](combat-build-history.md)
- Decisions: [`../adr/README.md`](../adr/README.md) (esp. 0002–0004, 0023, 0036–0040, 0046, 0055, 0057, 0149, 0155)
