# Actions — Self-Contained Game Actions

The action layer is the core unit of game behavior. Each action owns its full
lifecycle: prerequisites, execution, and events. Both telnet commands and the
web dispatcher call `action.run()` — the action handles everything.

## Architecture

```
Web:    frontend → websocket → action dispatcher → action.run()
Telnet: text → command.parse() → command.func() → action.run()
```

Actions call service functions directly (from `flows/service_functions/`).
They do not use the command system, dispatchers, or handlers.

## Key Files

- **`base.py`**: `Action` dataclass — base class with `run()`, `execute()`, `check_availability()`
- **`types.py`**: `ActionResult`, `ActionAvailability`, `ActionContext`, `TargetType`, `ActionInterrupted`
- **`models.py`**: `ActionEnhancement` — explicit FK model linking sources to base actions
- **`models/action_templates.py`**: `ActionTemplate` — `key` (#5381, ADR-5381-L; unique, nullable) holds
  the registry key of the coded action that resolves through the row, and
  `ActionTemplate.objects.for_action(key=, name=)` is the one lookup: by key, and by the seeded name
  only for a row that holds no key. `Action.resolve_action_template()`,
  `registry.social_action_for_template(template)`, the social action seeder and the consent seeder
  use it, so the name a player reads is free to change ("Calm" is `restore_sense`). Never find a
  template by its name in new code. `attempt_phrase` (#5381) is how the action reads while someone
  is trying it on a target, with `{target}` in it ("calm {target} down"; `actions/attempt_phrases.py`
  validates and renders it, `clean()` refuses an unknown placeholder), shown as "<Actor> is trying
  to <phrase>." (`world/scenes/pending_actions.py`). Also includes `consent_category` (nullable FK →
  `SocialConsentCategory`). Social templates are tagged by staff (or the seed loader). A contested
  social template (category social, single target) with no category is refused against a player
  character, whoever acts (#5412); any other uncategorized template is gated only by the master
  `allow_social_actions` switch. A target's consent settings close a social action to a sender
  through one decision, `social_action_closed_to_sender`, asked by the request service, by
  `SocialConsentPrerequisite` and by the persona menu (#5412). See `docs/systems/consent.md`.
  `resist_check_type` (nullable FK → `CheckType`, #4418) is the check a PC rolls when a story NPC
  uses the template on them; see "Playing the cast" below.
- **`kwarg_parsing.py`** (#4418): `truthy_kwarg(value)`. A yes/no kwarg arrives as a JSON bool on the
  web and a string on telnet; every action that takes one reads it through this, never `bool(...)`.
  `id_kwarg(value)` (#5403) reads an id the same way: an int or typed digits, else None.
- **`effect_configs.py`**: FK-backed config models (`ModifyKwargsConfig`, `AddModifierConfig`, `ConditionOnCheckConfig`)
- **`effects/`**: Effect handler package — dispatch registry and typed handlers
- **`enhancements.py`**: `get_involuntary_enhancements()` — query function for auto-applied enhancements
- **`prerequisites.py`**: `Prerequisite` base class with `is_met(actor, target, context)`;
  `SocialConsentPrerequisite` gates every social template action (see "Prerequisite
  implementations")
- **`registry.py`**: Action lookup by key (`get_action`) and by target type (`get_actions_for_target_type`)
- **`definitions/`**: Concrete action implementations grouped by category
  (e.g. `alterations.py` — `ResolveAlterationAction`, key `"resolve_alteration"`,
  REGISTRY backend, `target_type=SELF`; resolves pending Mage Scars via library
  template or scratch authoring, and takes the scar's `body_region` and `sight_text`
  (#5403). Shared by telnet `CmdMageScar` (which sets the spot only) and the web
  `PendingAlterationViewSet.resolve`, #1490. `SetScarLookAction` (key `"set_scar_look"`,
  #5403) changes where a Mage Scar she bears sits and what a magical sight reads of it; kwargs
  `scar_id` (the condition instance), `body_region`, `sight_text`. A value left out is kept and
  a blank one goes back to the scar's own. Web only, through `MageScarViewSet`;
  `covenants.py`: the covenant lifecycle actions (a vow's focus picks are thread perks
  since #4458, bought through the thread perk service, not here);
  `ritual.py` — `PerformRitualAction`, key `"perform_ritual"`, the
  action.run() seam for SERVICE/FLOW ritual performance shared by telnet
  `CmdRitual` and the web `RitualPerformView`, #1331; its `_precheck` refuses, before
  components and anima are spent, a thread retune (`check_thread_resonance_change`) that would
  fail, and `_service_result_line` appends the result's `message`; an imbuing rite's result
  also carries `new_perks_open` and, when true, the line "New perks are open on this thread."
  (the same as `ImbueAction`, via `world.magic.services.perks.new_perks_open`, #4458);
  `thread_perks.py` (#4458): `BuyThreadPerkAction` (`"buy_thread_perk"`), `RefundThreadPerkAction`
  (`"refund_thread_perk"`), `RenameThreadPerkAction` (`"rename_thread_perk"`) and
  `ShowThreadPerkAction` (`"show_thread_perk"`, #5403: switches a held perk on or off for one of
  the actor's personas; kwargs `holding_id`, `persona_id`, `shown`), REGISTRY,
  `target_type=SELF`, `category="magic"`. Kwargs are ids (`thread_id`, `perk_id`, `holding_id`)
  plus, on buy and rename, `custom_name`, `custom_description`, `custom_look_text` and
  `custom_sight_text`, so the web, telnet and REST callers pass the same things. `OwnsThreadPrerequisite` and `OwnsHoldingPrerequisite` check the thread or holding is the
  actor's own (declared as `required_input_names`, so an availability read without the id passes).
  Each calls the matching function in `world.magic.services.perks` and turns a `ThreadPerkError`
  into a failure `ActionResult` carrying the error's `user_message`; a perk the thread is not
  offered (`perk_is_offered`) is refused as "This perk does not fit this thread.", never as a perk
  that exists. Shared by telnet `threads perk buy|refund|rename` and the REST `ThreadPerkViewSet`
  (`/api/magic/thread-perks/`, `world/magic/views.py`);
  `drift_correction.py` (#4733, #5124): `PerformSettlingRiteAction` (`"perform_settling_rite"`,
  "Settle your aura"), REGISTRY, `target_type=SELF`, `category="magic"`; kwarg `components_provided`
  (the offered items, each held by the actor's own sheet); calls
  `world.magic.services.drift_correction.perform_settling_rite` for every waiting reflection and
  returns the outcome and one line per reflection, the actor's alone. Refuses, writing nothing, with
  no waiting reflection or no qualifying offering. Shared by telnet `aura settle <offering>` and the
  web `SettlingRiteView`. The older atone, decline and accept actions are gone (nothing settles
  without a reflection). The rite also carries out burden reflections (the Mire a Sineater carries,
  Absolve / Condemn / Succumb, #5177) and returns the Sinners' private lines as `RiteNotice` rows
  that the action sends once the rite has committed;
  `sineating.py` (#5177): `EntreatSineatingAction` (`"entreat_sineating"`, the Sinner's plea),
  `PerformSineatingAction` (`"perform_sineating"`, the Sineater's ritual) and `DeclineSineatingAction`
  (`"decline_sineating"`), REGISTRY, `target_type=SELF`, `category="magic"`; kwargs `partner_sheet_id`
  and `units` (not for decline). Entreat and perform share `_run_part`, which calls
  `pending_sineating_from` and `record_pending_sineating` in `world.magic.services.sineating`, so
  telnet and the web converge on one seam; `run_pose_sineating(actor, pending)` is what `PoseAction`
  calls after the pose it rides has posted, turning a late refusal into "Your pose was posted, but the
  Sineating did not happen: <why>". Sineating needs no anima and no fatigue;
  `gm_props.py` (#5124) adds `KindleResonanceAction` (`"stage_kindle"`, the room GM's gate, writes
  `kindle_by_gm`) and `GMListKindlingAction` (`"gm_list_kindling"`, scoped to a character in the
  GM's room); `CreateJournalEntryAction` also takes `reach_act_id` and `reach_resonance_id` together (#5327: a journal entry marks an act and has no bare reach; the entry and its reflection are one transaction, but a mark refused late (the weekly table, a worn payer) does NOT undo the entry: it stays posted, and `data.mark_line` carries the private line or the refusal with `data.mark_recorded` saying which); `PoseAction` and `CreateJournalEntryAction` take optional `reflect_choice` with
  `reflect_grant_id`, `reflect_resonance_id` or (#5177) `reflect_tether_id` and record a `Reflection` with the writing (checked
  before the pose posts; the room sees only the pose; the result `data` carries
  `reflection_recorded`); `PoseAction` also takes `sineating_role` (`entreat` or `perform`),
  `sineating_partner_id` and `sineating_units` (#5177), refuses a pose that carries both a reflection and a
  Sineating, takes `reach_resonance_id` (#5308: the resonance the pose reaches for, written once the pose has posted, paid when another player endorses it) and, with it, `reach_act_id` (#5327: a mark, `pending_mark_from` before the pose posts and `record_pending_mark` after, which pays the resonance at once and writes no reach; it rides beside a reflection or a Sineating; the result `message` carries the private line and `data.mark_recorded` says whether it paid, and a mark that cannot pay leaves the pose posted), and refreshes the writer's impulses once the pose posts (`refresh_impulses_for_character`); `CastTechniqueAction` carries `fury_resonance_id` into the combat
  declaration kwargs;
  `cast.py` — `CastTechniqueAction`, key `"cast_technique"`, the SCENE_ADAPTIVE
  seam for standalone technique casts — see "SCENE_ADAPTIVE Backend" below. A Soulfray refusal
  carries `data["soulfray_warning"]`, so the web look window can ask for consent in place (#5403);
  `combat_maneuvers.py` (#1453/#1452, Succor #1744, USE_ITEM/READY-pace #2120) — the
  non-cast/non-clash combat verbs as
  REGISTRY actions: `FleeAction`/`CoverAction`/`InterposeAction`/`SuccorAction`/
  `UseItemManeuverAction`/`ReadyAction`/
  `UpgradeComboAction`/`RevertComboAction`/`JoinEncounterAction`/`LeaveEncounterAction`/
  `RallyAction` (takes only the social action, #3771; the condition `rally` action declares it too
  whenever a fight is on for the helper or the target, joining an outside helper to the fight)/
  `DemoralizeAction`/`TauntAction`/`ParleyAction`
  (social maneuvers, #1590/#1591)/
  `ChargeAction`/`JoustAction` (mounted, #1843)/`StrikeAction` (key `combat_strike`, #4858:
  wraps `declare_strike`; kwargs `opponent_id` and `weapon_id` (web) or `weapon_name` (telnet),
  neither meaning bare hands; telnet `strike <opp> [with <weapon>]` / `combat strike`, web
  Strike as the focused card's leading pick with `StrikeControl`)/`AwaitOpeningAction` (key
  `combat_await_opening`, #4608: the waiting strike, wraps `declare_await_opening`; kwargs
  `technique_id`, `confirm_soulfray_risk`; telnet `combat await <technique> [soulfray]`, web
  `WaitingStrikeControl`)/`EngageAction`/`DisengageAction`
  (engagement locks, #2020; telnet `combat engage`/`combat disengage` since #3396;
  the web affordance #3396 deferred to #3381 never landed there — tracked in #3447)/
  `MarkAction` (#4603: a free act that writes only a `CombatMark`, never a
  `CombatRoundAction`; telnet `combat mark <opp>`, web opponent menu "Mark")/
  `DodgePlanAction` (key `combat_dodge`, #4676: sets this round's dodge plan while declaring;
  kwargs `dodge` (false turns it off), `position_id` or `place`; telnet
  `combat dodge [<place>|here|off]`, web Your Turn "If you're attacked this round"; not in the
  available-actions list, dispatched by key)/
  `PullForTheRoundAction` (key `combat_pull`, #5066, `definitions/round_pull.py`: a thread
  pull declared on its own for the round, no action slot; kwargs `pull_tier`,
  `pull_thread_ids` (any resonances) and `pull_payers` (`{thread_id: resonance_id}`, the
  resonance paying each thread, else its leading one, #5123); telnet
  `combat pull <tier>=<thread>[:<resonance>][,...]`) (keys
  prefixed `combat_`). `DodgeSettingsAction` (key `dodge_settings`, #5066,
  `definitions/dodge_settings.py`: her standing dodge answers for the fight, kwargs
  `technique_id`, `save_default`, `into_soulfray`, `auto_pull`, `pull_tier`; telnet `combat dodgewith|dodgedefault|autopull`, and `accept|decline
  dodgesoulfray` for the Soulfray check-in).
  `SuccorAction` (key `combat_succor`) wraps `declare_succor` — always
  names a specific ally (no "any ally" path, unlike Interpose). `UseItemManeuverAction`
  (key `combat_use`, #2120) wraps `declare_use_item` — a primary maneuver (consumes the
  round's action slot); resolves the item by `item_instance_id` (web) or held-item name
  (telnet) and takes an optional ally/opponent target. `ReadyAction` calls
  `maybe_resolve_on_ready` after a toggle lands on ready=True (#2120) so `PaceMode.READY`
  encounters resolve the moment everyone is ready.
  Each `execute()` resolves the actor's active `CombatParticipant`/encounter and calls the
  existing combat service; shared by telnet `CmdCombat` (`combat <subverb>`) and the web
  `CombatEncounterViewSet`. `yield` is not here — `YieldAction` (`duels.py`) is reused. The one
  new service is `toggle_action_ready`, extracted from the inline web `ready` toggle;
  `gm_combat.py` (#1494, create #3388) — the GM combat-encounter lifecycle Actions, all
  REGISTRY, `category="combat"`: `CreateEncounterAction` (key `create_encounter`, #3388,
  `target_type=SELF`) resolves the actor's room's active scene via `get_active_scene()` and
  gates on `world.combat.permissions.can_create_encounter_for_scene` (staff/scene-GM/scene-
  co-owner — deliberately broader than the other seven actions below, which gate on
  `_actor_may_gm_encounter`, staff-or-`is_gm`-only, since they act on an *existing* encounter
  whose scene GM is presumably already settled); creates the `CombatEncounter` with an
  optional `pace_mode` kwarg (default `PaceMode.TIMED`) and calls the shared
  `world.combat.services.finalize_new_encounter` (room-defaulting + escalation-curve
  assignment) — the same tail the web `CombatEncounterViewSet.perform_create` calls, so
  telnet and web never diverge on what a freshly created encounter looks like.
  `BeginEncounterRoundAction` (`begin_encounter_round`, `target_type=AREA`) advances
  BETWEEN_ROUNDS → DECLARING; `ResolveEncounterRoundAction` (`resolve_encounter_round`)
  resolves the current DECLARING round; `AddOpponentAction` (`add_opponent`) spawns an NPC
  opponent from a `ThreatPool` (it and `spawn_creature` take an optional `level` kwarg, held
  to the GM's rank limit by `check_level_refusal`; blank is resolved by
  `world.combat.services.resolve_opponent_level`, #5405); `AddEncounterParticipantAction`/
  `RemoveEncounterParticipantAction` (`add_encounter_participant`/
  `remove_encounter_participant`) enroll/mark-removed a PC; `PauseEncounterAction`
  (`pause_encounter`) toggles the round timer; `EndEncounterAction` (`end_encounter`)
  force-completes as ABANDONED; `PreviewOpponentDefaultsAction` (`preview_opponent_defaults`)
  previews a tier's scaling formula output without mutating state. Shared by telnet
  `CmdEncounter` (`encounter <subverb>`, `commands/encounter.py`) and the web
  `CombatEncounterViewSet`;
  `locations.py` — `RoomEditAction`, key `"edit_room"` (#1470, widened #2452),
  owner-or-tenant-gated (`IsRoomTenantPrerequisite`) edit of the current room's
  name/description/public-listing via
  `world.locations.services.set_room_display_data`; shared by the telnet `room` family (`CmdRoom`)
  + web dispatch. Plus the #670 Room Builder family (all REGISTRY, `target_type=SELF`, thin over
  `world.buildings.room_services` / `world.locations.services`): `DigRoomAction` (`"dig_room"`),
  `ResizeRoomAction` (`"resize_room"`), `RemoveRoomAction` (`"remove_room"`), `LinkRoomsAction`
  (`"link_rooms"`), `UnlinkRoomsAction` (`"unlink_rooms"`), `RenameExitAction` (`"rename_exit"`),
  `PlaceRoomAction` (`"place_room"`, #670 PR2 — cosmetic map-grid re-placement for canvas drag),
  `SetBuildingStyleAction` (`"set_building_style"`, #1469 — dress the building in a style; default
  tier open, throwback tier gated on codex knowledge via `can_build_style`),
  `PlaceFixtureAction`/`RemoveFixtureAction` (`"place_room_fixture"`/`"remove_room_fixture"`,
  #1514 close-out — comfort fixtures over `place_decoration`/`remove_decoration`),
  `AssignRoomTenantAction` (`"assign_room_tenant"`, kwarg `kind` = guest/tenant/trustee,
  #3902; `IsRoomTenantPrerequisite`, the service decides the exact rung), `EndRoomTenancyAction`
  (`"end_room_tenancy"`), `SetPrimaryHomeAction` (`"set_primary_home"`,
  `IsRoomTenantPrerequisite` — widened #2036 to owner-OR-tenant standing, not a direct
  tenancy row only), `TagRoomResonanceAction`/`UntagRoomResonanceAction`
  (`"tag_room_resonance"`/`"untag_room_resonance"`, #2036 — thin wrappers over
  `world.magic.services.gain.tag_room_resonance`/`untag_room_resonance`, same
  `IsRoomTenantPrerequisite` gate; tagging also requires the caller has claimed the
  resonance, mirroring the pose/scene-entry endorsement claimed-resonance check),
  `CommissionDecorationAction` (`"commission_decoration"`),
  `StartExtensionAction` (`"start_building_extension"`), and the #1930 condition family
  `SettleBuildingArrearsAction` (`"settle_building_arrears"`), `RefurbishBuildingAction`
  (`"refurbish_building"` — the priced condition restore; distinct from the
  `start_building_renovation` kind-swap), `PrepareBuildingAction` (`"prepare_building"` —
  `confirm` commissions the BUILDING_PREPARATION cleanup project, funded via
  `project/donate` + sped by `project/check` Household Command),
  `ToggleUltraUpkeepAction` (`"toggle_ultra_upkeep"`) — bare invocation returns the
  owner-only condition/arrears status + cost quote, `confirm=True` pays/commissions
  (thin over `world.buildings.condition_services`). Structural verbs reuse
  `IsRoomOwnerPrerequisite`; success messages carry `Space: used/total`. Web-addressable
  anchors (#670 PR2): structural actions resolve an explicit `room_id` kwarg first
  (`_resolve_room`; `to_room_id` on link, `exit_id` on unlink/rename scoped to the anchor
  room) and fall back to `actor.location`; `IsRoomOwnerPrerequisite` reads `room_id` via
  the kwargs-via-context convention and gates on the *resolved* room. `set_primary_home`
  stays deliberately location-anchored (tenant verb);
  `details_box.py` (#5403): `EditDetailsBoxAction` (`"edit_details_box"`, REGISTRY,
  `target_type=SELF`, web only), what a non-primary persona shows. Kwargs:
  `persona_id` (empty for the persona the worn kit disguise is worn as); `species_id`, `gender_id`, `pronouns_id`, `age`,
  `height_band_id`; `traits` (`trait_id`, `option_id`, `text`);
  `hidden` (exactly one of `trait_id`, `marking_id`, `scar_template_id`,
  `corruption_condition_id`, with `how`). A claim,
  `option_id`, `text` or `how` left out is kept and an empty one clears it. Wraps
  `world.forms.services.details_editor.edit_details`, which scopes every id to the actor's sheet
  and gives no new look roll. Shared by the REST editor (`/api/forms/details-box/...`);
  `personas.py` — `SetActivePersonaAction`, key `"set_active_persona"` (#1347), REGISTRY backend,
  `target_type=SELF`, kwarg `persona_id`; the single action.run() path for set-active shared by
  telnet `CmdPersona` and the web `PersonaViewSet.set_active`. Validates the persona belongs to
  the actor's own sheet; wraps `world.scenes.services.set_active_persona` (the sole mutator).
  Pose/sdesc reflection of the active persona is #1109's scope, not this action;
  `forms.py` — `ShiftFormAction` / `RevertFormAction`, keys `"shift_form"` / `"revert_form"`
  (#1111 slice 4), REGISTRY backend, `target_type=SELF`; thin wrappers around
  `world.forms.services.assume_alternate_self` / `revert_alternate_self`. Shift validates that
  `alternate_self_id` belongs to the actor's sheet and is **not** `in_control`-gated
  (forced/inadvertent shifts are the point). Revert (`attempt_revert_form`, #4802, #4887): a compulsion rolls its
  `REVERT_FORM` resist check; with none, a `TALKED_DOWN` self Audere brought out whose
  `emergence_condition` is active is refused (`RevertBlockedError.user_message`) until she is talked down (a landed
  `RallyAction` or the combat Rally maneuver sets `ConditionInstance.rallied` on that condition through `record_rally_landed`, or her break-free ends it); anyone else,
  a character whose compulsion has ended included, reverts freely. Shared by telnet and the web
  dispatcher;
  `fatigue.py` — `RestAction`, key `"rest"` (#1491/#1524), REGISTRY backend, `target_type=SELF`;
  spend `FatigueConfig.rest_ap_cost` action points (25) to wipe fatigue, with no daily limit
  (#5381). Gated by `CanRestPrerequisite` (own home only, not in combat). Wraps `world.fatigue.services.rest`; shared by telnet `CmdRest`
  and the web `RestView`;
  `dreams.py` — `SleepAction` (key `"sleep"`): since #5381 the first Sleep of an in-character
  day also wipes fatigue (`world.fatigue.services.wipe_fatigue_on_sleep`), when the character
  is not in a fight and the Sleeping condition landed; any other Sleep only sleeps. A sleeper
  is on the dream side only while a condition opens it for her, so `descend`, `ascend` and
  `dreamwalk` refuse a plain sleeper;
  `goals.py` (#1350, reworked by #5381: goals have no domain and no weekly limit) — three
  REGISTRY actions, all `target_type=SELF`, thin over `world.goals.services`, a `GoalError`
  becoming a failure `ActionResult(exc.user_message)`: `SetCharacterGoalsAction` (key
  `"set_character_goals"`, kwarg `goals`: every row `{id?, title, description, points}`
  plus the four visibility keys; the service checks the points against the total
  and the most one goal may hold), `LogGoalProgressAction` (`"log_goal_progress"`, kwargs
  `goal`, `title`, `content`, `is_public`; the first entry of a week earns the goal source's
  reverie; since the owner's ruling of 2026-12-06 it also takes `quirk`, a `Quirk`, and then
  writes the entry about that like or struggle through
  `world.quirks.services.log_quirk_entry`: one journal, the same weekly XP cap, no reverie;
  a request that names a goal and a quirk is refused, ADR-5381-K) and `CompleteGoalAction` (`"complete_goal"`, kwarg `goal_id`, the actor's own
  goal; the first completion of a real month pays `QuirkConfig.goal_completion_xp`). Shared
  by telnet `CmdGoal` and the web `CharacterGoalViewSet` / `GoalJournalViewSet`;
  `quirks.py` (#5381) — four REGISTRY actions, all `target_type=SELF`, `category="quirks"`,
  a `QuirkError` becoming a failure `ActionResult(exc.user_message)`: `CreateQuirkAction`
  (`"create_quirk"`, kwargs `kind`, `name`, `description` and the four visibility keys),
  `UpdateQuirkAction` (`"update_quirk"`, kwargs `quirk_id` and any of `name`, `description`,
  `status`, the visibility keys), `DeleteQuirkAction` (`"delete_quirk"`, kwarg `quirk_id`;
  refused when the quirk has a record) and `AnnotateTaggedCheckAction`
  (`"annotate_tagged_check"`, kwargs `tagged_check_id`, `note`: the player's note on one use
  in their own record, over `world.quirks.check_context.set_tagged_check_note`). Each
  resolves its id against the actor's own sheet, so another character's quirk or record is
  "not found". Shared by telnet `CmdQuirk` (and `CmdGoal` for the note) and the web
  `QuirkViewSet` / `TaggedCheckViewSet`. All seven goal and quirk keys are in
  `OFFSCREEN_ACT_KEYS`;
  **the check context on a roll (#5381):** an action that rolls for its player takes three
  kwargs, named the same on every path: `tag_goal_id`, `tag_quirk_id` and `spend_reverie`.
  `scene_checks.py`'s `check_context_from_kwargs(actor_sheet, kwargs)` turns them into a
  `world.quirks.types.CheckContext`, None when the roll carries none, or a failed
  `ActionResult` with the reason an entry was refused; `SceneSelfCheckAction` and
  `AnswerCheckCallAction` pass it to `_perform_and_broadcast_self_check`, which opens it
  just before the roll (`open_check_context`) and settles it once the roll is recorded
  (`settle_check_context`) in one transaction. The scene action, the cast, the mission step
  and the combat declaration read the same three fields in their own services (see
  `docs/systems/quirks.md`); a combat declaration that names an entry not the roller's own
  raises `ActionDispatchError.CHECK_CONTEXT_REFUSED`. `actions.services.start_action_resolution`
  and `PendingActionResolution` carry `outcome_lift` (1 when a reverie was spent), so a
  paused GATED resolution lifts the same roll when it resumes;
  `npc_services.py` — `StartNPCInteractionAction` / `ResolveNPCOfferAction` /
  `EndNPCInteractionAction`, keys `"npc_start"`, `"npc_resolve"`, `"npc_end"` (#1493), REGISTRY
  backend, `target_type=SELF`; thin wrappers around `world.npc_services.services.start_interaction`,
  `resolve_offer`, and `end_interaction`. Shared by telnet `CmdHire` and the web
  `InteractionViewSet`. The start message names whoever answered: the persona asked for
  by id, the placement materialized in the room, or the nameless role (#3657 tranche 14:
  a named persona had been greeted by the role's name). Three more tranche-14 lines in
  this layer: `crafting.py`'s attach, create and detach actions now carry a message
  ("You work Glow into plain sword (Common quality).", "The work fails; Glow does not
  take.", "You craft Fang (Common quality).", "You strip Glow from plain sword."), since
  data alone left telnet silent; and `tasking.py` names an agent by `persona.name`, never
  `str(persona)` ("Wren (Established)"). The whole town group is typed in
  `integration_tests/test_working_the_town_journeys.py`. Tranche 15's lines in this layer:
  `positioning.py`'s `MoveToPositionAction` carries `CombatMovementPrerequisite` (#4607): a character
  with an ACTIVE `CombatParticipant` in a live encounter in their room moves only while the round is
  DECLARING and `movement_budget.hops_left` is above 0, and `execute()` then spends one hop
  (`spend_combat_hop`); RESOLVING and BETWEEN_ROUNDS refuse with a reason. `_positioning_actions`
  builds move entries by hand, so it asks the prerequisite itself and puts the refusal or the
  "N hops left this round." line on each entry. `positioning.py` (#4663) also holds `take_flight` (`TakeFlightAction`, `CanFlyPrerequisite`), `land`
  (`LandAction`, `AirbornePrerequisite`) and `pass_held_ground` (`PassHeldGroundAction`, kwargs
  `position_id`, optional `approach_id`); each carries `CombatMovementPrerequisite` and spends hops in a
  DECLARING round. From #4675 it also holds `perform_stunt`
  (`PerformStuntAction`; kwargs `feature_id`, `position_id` for the destination, optional `approach_id`; the
  roll and move are `world.areas.positioning.stunts.perform_stunt`; one hop in a declaring round, a miss
  included), `gm_attach_feature` (`position_id`, `feature_type_id`, optional `square_x`/`square_y`) and
  `gm_detach_feature` (`feature_id`); the two GM actions check `_actor_may_gm_place` inside `execute`.
  `ActionRef.feature_id` exists for them, and `_dispatch_registry` forwards `ref.position_id`,
  `ref.feature_id` and `ref.approach_id` into the action's kwargs (a ref's `approach_id` overrides the same
  key in `kwargs`; only stunt and pass refs set it). `MoveToPositionAction` derives the mover's traversals (`player_traversals`) and spends a
  wall crossing's cost; entering held ground stops a player character however she moves on the
  ground, landing included ("You are stopped by <name>."; NPC walkers and climbers stop, NPC fliers
  and leapers pass). The pass roll is narrated to the room ("<name> gets past <holder> into
  <place>."). Telnet
  `position/fly`, `/land`, `/pass <name>`. `positioning.py`'s `SetTheStageAction` names what it staged ("You set the stage with Lone
  Dais: Center."; it had answered with no message), and `distinctions.py`'s
  `GMAwardDistinctionAction` searches quietly and answers an absent name itself ("Could not
  find 'Nobody'.", as `GrantItemAction` does) and refuses a distinction already at its
  highest rank before the sheet-update request charges XP for a no-op; both are typed in
  `integration_tests/test_granting_and_staging_journeys.py`. Tranche 16's line here:
  `ceremonies.py`'s `CeremonySpeechAction` names the speaker by `speech.speaker.name`
  (`str(persona)` read "Marrow (Primary)"); the ceremony, conversion, prayer and vision
  actions are typed in `integration_tests/test_keeping_the_faith_journeys.py`. Tranche
  19's line here: `locations.py`'s `AssignRoomTenantAction` names the grantee by
  `tenant.name` ("Hobb (Primary) now holds a key here." before); the room family and
  `gm_props.py`'s two staging actions are typed in
  `integration_tests/test_shaping_the_house_journeys.py`;
  `relationships.py` (#3957, was #1485) — the tie verbs, all REGISTRY backend, wrapping
  `world.relationships.services`: `DeclareLabelAction` (key `"declare_label"`, defaults
  Private awareness), `ShiftLabelAction` (`"shift_label"`), `EndLabelAction` (`"end_label"`),
  `AdvanceLabelAwarenessAction` (`"advance_label_awareness"`, forward-only), `SetTieAllocationAction`
  (`"set_tie_allocation"`, this week's AP), `AdvanceRelationshipTierAction`
  (`"advance_relationship_tier"`, a capstone journal entry + XP), `SetTieSummaryAction`
  (`"set_tie_summary"`). The three label-row actions (`Shift`/`End`/`AdvanceLabelAwareness`) take
  a `label` kwarg the caller already owns (`_LabelRowAction._own_label` refuses one that isn't
  theirs); every other action takes `side` (one of the actor's own ties), `target_persona` (the
  face meant, held from the face the actor wears, resolved via `get_or_create_side`) or
  `target_companion`, because a tie is between faces (#5403). Shared `BaseRelationshipAction` reuses
  `HasCharacterSheetPrerequisite` from `actions.prerequisites`. Shared by telnet `CmdRelationship`
  (`relationship <subverb>`) and the web tie panel; no consent gate (ADR-0024). Plus
  `RelationshipBumpAction` (`"relationship_bump"`, #1699, unchanged) — the ambient +/-1 nudge;
  `progression_rewards.py` (#1348) — the 7 progression-reward verbs, all REGISTRY backend,
  `target_type=SELF`: `ClaimKudosAction` (key `"claim_kudos"`; wraps `claim_kudos_for_xp`),
  `NominateAction` / `WithdrawNominationAction` (keys `"nominate"` / `"withdraw_nomination"`;
  wrap `nominate` / `withdraw_nomination` in `services.nominations`, #3738, which replaced
  the vote budget),
  `ClaimRandomSceneAction` / `RerollRandomSceneAction` (keys `"claim_random_scene"` /
  `"reroll_random_scene"`; wrap `claim_random_scene` / `reroll_random_scene_target` in
  `services.random_scene`), `SetPathIntentAction` / `ClearPathIntentAction` (keys
  `"set_path_intent"` / `"clear_path_intent"`; wrap `set_path_intent` / `clear_path_intent`
  in the new `world.progression.services.path_intent` module). Shared by telnet
  `CmdKudos` (`kudos`) / `CmdNominate` (`nominate`) / `CmdRandomScene` (`randomscene`, alias
  `rscene`) / `CmdPathIntent` (`pathintent`) and the web `ClaimKudosView` / the nomination
  views / `RandomSceneViewSet` / `PathIntentViewSet`; closes the ADR-0001 "web bypasses
  actions" gap for these reward capabilities. Every one is typed through the handler in
  `integration_tests/test_earning_your_keep_journeys.py` (#3657 tranche 12), as are
  `progression.py`'s `ManageTrainingAction` / `PurchaseUnlockAction` (and, #5326, `AnswerMentoringAction`, key `answer_mentoring`: a mentor's accept, decline or stop, answering as an account, with `account` a server-supplied kwarg the REST view passes and telnet leaves to the actor's own account), whose unknown-id
  refusals are now sentences of their own rather than the ORM's "matching query does not
  exist";
  `scene_reactions.py` (#1341) — the three "upvote an interaction" REGISTRY actions, all
  `target_type=SELF`: `ToggleFavoriteAction` (key `"toggle_interaction_favorite"`, wraps
  `world.scenes.reaction_toggle_services.toggle_interaction_favorite`),
  `ToggleReactionAction` (`"toggle_interaction_reaction"`, wraps `toggle_interaction_reaction`),
  `ReactToWindowAction` (`"react_to_window"`, wraps `react_to_window` / `react_to_interaction`,
  picking the lazy-open path for `lazy_open` kinds). The two toggle viewsets call the toggle
  services these Actions wrap; `ReactionWindowViewSet` already called the window services directly
  and is unchanged — `ReactToWindowAction` wraps them so telnet reaches the same seam (web does not
  call it). Shared with telnet `CmdReact`.
  `covenants.py` (#1346) — nine REGISTRY actions, all `target_type=SELF`, thin wrappers over
  `world.covenants.services`; `CovenantError` → failure `ActionResult(exc.user_message)`:
  `EngageCovenantMembershipAction` (key `"engage_covenant_membership"`),
  `DisengageCovenantMembershipAction` (`"disengage_covenant_membership"`),
  `LeaveCovenantAction` (`"leave_covenant"`), `KickCovenantMemberAction` (`"kick_covenant_member"`),
  `AssignCovenantRankAction` (`"assign_covenant_rank"`),
  `TransferTopRankAction` (`"transfer_covenant_top_rank"`),
  `StandDownBattleCovenantAction` (`"stand_down_battle_covenant"`).
  Shared by telnet `CmdCovenant` (`covenant <subverb>`) and the web covenant viewsets (both
  converge on the same service layer). Covenant induction and banner-call rise reach their services
  through the `RitualSession` seam (`CmdRitual` + the adapter registry in
  `commands/ritual_adapters.py`) rather than direct Actions — the adapters translate telnet tokens
  into the typed `DraftParse`/`JoinParse` structures and the existing session services handle
  the rest. `DepositCovenantFundsAction` (`"deposit_covenant_funds"`) /
  `WithdrawCovenantFundsAction` (`"withdraw_covenant_funds"`, #2992) round out the file — thin
  wrappers over `world.covenants.treasury.deposit_covenant_funds`/`withdraw_covenant_funds`
  instead of `world.covenants.services` (the treasury lives in its own module): deposit is open
  to any active member (core or minor), withdrawal is gated by `membership.rank.tier <=
  treasury.spend_rank_max`. Shared by telnet `CmdCovenant`'s `deposit`/`withdraw` subverbs
  (which resolve the caller's own membership and pass the instance directly via the
  `membership` kwarg) and the web `TreasuryPanel` (`frontend/src/covenants/components/
  TreasuryPanel.tsx`), which dispatches through the generic action-dispatch endpoint with
  only `covenant_id`/`amount` (no membership id on the wire — REST kwargs are JSON-only,
  see the `objectdb_target_kwargs`/REST-dispatch note above). Both actions' shared
  `_resolve_actor_membership(actor, kwargs)` helper handles this dual shape: a genuine
  `CharacterCovenantRole` instance under `kwargs["membership"]` (telnet) is used as-is —
  gated by `isinstance()`, so a bare id under that same key (a malformed/forged web POST)
  is never trusted as a resolved instance — and otherwise falls back to resolving the
  ACTOR'S OWN active membership from `kwargs["covenant_id"]`; a client can never name
  someone else's membership from the wire.
  `events.py` (#1499) — the event lifecycle + invitee RSVP verbs, all REGISTRY backend,
  `target_type=SELF`: `CreateEventAction` (key `"event_create"`, acts as the caller's active persona),
  `ScheduleEventAction` / `StartEventAction` / `CompleteEventAction` / `CancelEventAction`
  (`"event_schedule"` / `"event_start"` / `"event_complete"` / `"event_cancel"`, account-authorized —
  pass `actor=None` + `account` kwarg; the host/GM/staff gate mirrors the DRF permission classes),
  `InviteToEventAction` (`"event_invite"`, account-authorized), `RespondInvitationAction`
  (`"respond_invitation"`, acts as the invitee's active persona). Each wraps its
  `world.events.services` counterpart; shared by telnet `CmdEvent` (`event <subverb>`) and the web
  `EventViewSet` / `EventInvitationViewSet`; no consent gate (ADR-0024).)
  `channels.py` (#3299, ADR-3299) - the player channel verbs, all REGISTRY, account-authorized
  (`actor=None` + an `AccountDB` instance as `account`; anything else refuses): `post_to_channel`,
  `join_channel`, `leave_channel`, `set_channel_mute`, `set_channel_identity`, and staff
  `delete_channel_message` / `ban_channel_author`, wrapping `world.channels.services`. Shared by
  telnet `CmdChannel` and the `/api/channels/` views. Channels are our own OOC models (Evennia's
  `@channel` and `DEFAULT_CHANNELS` are retired); a speaker is a roster tenure chosen per channel,
  never an account name; covert orgs get no channel; a house's ORG channel keeps the #1884 vassal
  cascade (a covert vassal cuts its branch). Web writes go through REST, because dispatch strips
  `account` (see "Server-supplied kwargs" below).
  `sanctum.py` (#1497) — 7 REGISTRY actions, all `target_type=SELF`, `category="magic"`,
  wrapping the existing sanctum services. Keys: `sanctum_install`
  (`perform_sanctification` + homecoming-offer link), `sanctum_homecoming`
  (`perform_homecoming_ritual` — sacrifice resonance to grow Sanctum's Homecoming pool),
  `sanctum_purging` (`perform_purging_ritual` — change Sanctum's consecrated resonance type,
  draining grown resonance as the cost),
  `sanctum_weave` (weave a SANCTUM-anchored thread: `slot=personal|covenant|helper`),
  `sanctum_dissolve` (`perform_dissolution`, soft-delete — see dissolution note below),
  `sanctum_absorb` (`absorb_sanctum_pool` — drain the weaver's pending weaving/owner-bonus
  pool into spendable resonance currency), `sanctum_sever` (retire a
  SANCTUM-anchored thread by name or id). Module-level helpers: `sanctum_in_room(location)`
  (returns active `SanctumDetails` for the room, excludes dissolved), `room_profile_for_location`
  (resolves `RoomProfile` from an Evennia location). Shared by telnet `CmdSanctum` and the
  web `SanctumViewSet` (`world/magic/views_sanctum.py`), which now dispatches all 7 ops
  through `Action().run(actor=request.user.puppet, ...)` (#1497).
  `motif_style.py` (#2030) — three REGISTRY actions, all `target_type=SELF`,
  `category="magic"`: `BindMotifStyleAction` (key `"bind_motif_style"`),
  `UnbindMotifStyleAction` (`"unbind_motif_style"`), `ListMotifStylesAction`
  (`"list_motif_styles"`). Thin wrappers over `world.magic.services.motif_style`
  (`bind_motif_style`/`unbind_motif_style`/`motif_style_bindings`). Shared by telnet
  `CmdMotif` (`commands/motif.py`, `motif <subverb>`) and the web `MotifStyleViewSet`
  (`world/magic/views_motif_style.py`).
  `motif_facet.py` (#5021) — `BindMotifFacetAction` (`"bind_motif_facet"`) and
  `UnbindMotifFacetAction` (`"unbind_motif_facet"`), kwargs `facet` + `resonance`, same
  base and surfaces as the style actions, over `world.magic.services.motif_facet`;
  `ListMotifStylesAction` lists facets too (`data.facet_bindings`).
  `gift_acquisition.py` (#2116) — 3 REGISTRY actions, all `target_type=SELF`,
  `category="magic"`, thin wrappers over previously-uncalled acquisition services:
  `PurchaseGiftUnlockAction` (key `"purchase_gift_unlock"`, kwargs `gift_unlock_id` +
  optional `teacher_tenure_id`; wraps `spend_xp_on_gift_unlock` — the XP gate, does not
  acquire the gift), `AcceptTechniqueOfferAction` (`"accept_technique_offer"`, kwarg
  `offer_id`; wraps `accept_technique_offer` — the acquisition step, implicitly acquires
  the gift on the first technique learned from it), `AcceptThreadWeavingOfferAction`
  (`"accept_thread_weaving_offer"`, kwarg `offer_id`; wraps the pre-existing
  `accept_thread_weaving_unlock`, giving it telnet parity — the web
  `ThreadWeavingTeachingOfferViewSet.accept` now dispatches through this same Action
  instead of calling the service directly). Shared by telnet `CmdLearn`
  (`commands/gift_learning.py`) and two new web endpoints (`POST
  /api/magic/gift-unlocks/purchase/`, `POST /api/magic/technique-offers/accept/`).
  `battles.py` (#1592/#1710/#1712/#1713/#2010) — nine REGISTRY actions, all `category="battle"`:
  `BeginBattleRoundAction` (key `"begin_battle_round"`, `target_type=AREA`, GM/staff),
  `ResolveBattleRoundAction` (`"resolve_battle_round"`, `target_type=AREA`, GM/staff;
  auto-concludes via `check_victory` when a side crosses threshold),
  `ConcludeBattleAction` (`"conclude_battle"`, `target_type=AREA`, GM/staff; natural win →
  timer → DEFENDER_MARGINAL default), `DeclareBattleActionAction` (`"declare_battle_action"`,
  `target_type=SELF`, player). `DeclareBattleActionAction` dispatches all 12
  `BattleActionKind` values through the same generic `action_kind`/`target_unit`/
  `target_ally`/`scope`/`target_place`/`target_side`/`target_fortification` kwargs it
  always had — #1712 added ROUT/RALLY/REPEL/HOLD, #1713 added BREACH/FORTIFY, #1714
  added REPOSITION, #1715 added SET_ENVIRONMENT, and #2007 added MOVE, all with zero
  new Action classes; all new-kind validation
  (command scope, `PlaceScopeRequiredError`, the #1713 Fortification target/ownership
  checks, `InvalidEnvironmentScopeError`/`MissingEnvironmentTargetError`) lives in
  `world.battles.services.declare_battle_action`. `ChallengeChampionDuelAction`
  (`"challenge_champion_duel"`, `target_type=AREA`, player, #1710) rounds out the file,
  binding a `BattlePlace` to a lethal duel via `open_champion_duel`. Shared by telnet
  `CmdBattle` (`battle <subverb>`, `src/commands/battle.py`) — every `BattleActionKind`,
  including SET_ENVIRONMENT, MOVE, and REPOSITION, has a matching `battle declare`
  subverb (#2007 wired REPOSITION's, which had been declarable through this Action
  since #1714 but never had a telnet subverb — a gap this doc used to paper over —
  and added MOVE's alongside it). Five more
  JUNIOR-trust GM actions (#2010 — the staging pipeline, thin wrappers over
  `world.battles.staging`): `CreateBattleAction` (`"create_battle"`, `target_type=SELF`
  — stages a new Battle, optionally cloning a catalog `BattleMapBlueprint` in the same
  call; also grants the creator `is_gm` on the battle's backing Scene),
  `StageBattleMapAction` (`"stage_battle_map"`), `SpawnBattleUnitsAction`
  (`"spawn_battle_units"`), `EnlistBattleParticipantAction`
  (`"enlist_battle_participant"`) — all `target_type=SELF`, battle-scoped, re-verifying
  `_actor_may_gm_battle` in `execute()` since `MinimumGMLevelPrerequisite` alone only
  proves general JUNIOR+ trust, not standing over the specific battle — and
  `BrowseBattleCatalogAction` (`"browse_battle_catalog"`, `target_type=SELF`, read-only,
  not battle-scoped). Shared by telnet `CmdBattle`'s `create`/`stage`/`spawn`/`enlist`/
  `maps`/`units` subverbs and the web `StagingPanel`
  (`frontend/src/battles/components/StagingPanel.tsx`) via the generic dispatch seam.
  See `docs/systems/battles.md#staging-2010` for the full contract.
  `room_features.py` (#1234) — two REGISTRY actions, both `target_type=SELF`,
  `category="items"`: `StartRoomFeatureProjectAction` (key `"start_room_feature_project"`)
  — generic install/upgrade project starter for any PROJECT-mechanism `RoomFeatureKind`
  (LAB, Command Center, future kinds); three-way branch (no existing instance → fresh
  install, gated on `install_mechanism`; existing instance of the same kind → upgrade,
  level-gated; existing instance of a different kind → blocked, one-feature-per-room)
  creates a `ROOM_FEATURE_PROGRESSION` `Project` + `RoomFeatureProgressionDetails` row —
  funding/resolution reuse the existing generic Project machinery (`project/donate`,
  `scan_active_projects`). `RepairLabStationAction` (`"repair_lab_station"`) — thin
  wrapper over `world.items.crafting.station.repair_station_durability`; resolves the
  active LAB `RoomFeatureInstance` for the actor's room, gates on the same
  owner/tenant standing as install/upgrade (`can_modify_room_features`), and charges
  the actor's purse in coppers. Both gated by `_resolve_active_persona` +
  `can_modify_room_features`. Shared by telnet `CmdLabStation` (`station <subverb>`,
  `src/commands/crafting_station.py`) and the web `LabStationViewSet`
  (`/api/items/lab-stations/`);
  `domains.py` (#2239, #696 gaps 5+6) - eight REGISTRY actions, all `target_type=SELF`,
  `category="domains"`, making the CG/seed-only domain services reachable in play:
  `AddDomainHoldingAction` (key `add_domain_holding`) and
  `StartDomainImprovementAction` (`start_domain_improvement`) - thin over
  `houses.services.add_holding`/`start_domain_improvement`, gated on
  `can_administer_domain` (an org leader OR the `domain-steward` office holder);
  `AppointDomainOfficeAction` (`appoint_domain_office`) and
  `VacateDomainOfficeAction` (`vacate_domain_office`) - leadership-only
  (`is_org_leader`), thin over `societies.office_services`; `AssignGarrisonAction`
  (`assign_garrison`) and `RelieveGarrisonAction` (`relieve_garrison`) - thin over
  `houses.services.assign_garrison`/`relieve_garrison`, gated on
  `can_administer_domain` for the target domain (the service itself re-checks the
  unit's `owner_org` matches); `GrantMaterialAction` (`grant_materials`) and
  `SetAskingPriceAction` (`set_asking_price`) (#696 gap 6) - thin over
  `world.items.services.org_materials.grant_material_stock`/`set_asking_price`,
  which themselves gate on `can_steward_org` (the org-level half of
  `can_administer_domain`) and surface `ItemError.user_message` on refusal. Each
  action resolves its
  `domain_id`/`holding_kind_id`/`holder_persona_id`/`unit_id`/`organization_id`/
  `material_category_id`/`recipient_sheet_id` from a plain int
  (REST-safe, no ObjectDB FKs). The first four are shared by telnet `CmdDomain`
  (`domain <subverb>`, `src/commands/domains.py`); the garrison and materials
  pairs have no `CmdDomain` subverb yet (REST/action dispatch only - telnet
  wiring is a separable follow-up, same as the React domain panel). The office's
  `feeds_check` trait is declared but not yet wired into the improvement check,
  see the `OrganizationOffice` note in `world/societies/CLAUDE.md`;
  `areas.py` (#696 gap 3) - one REGISTRY action, `target_type=SELF`, `category="areas"`:
  `DeclareElevationAction` (key `declare_elevation`) - the earned, player-facing
  sibling of the warrant-gated staff `EditAreaAction` level edit
  (`world_builder.py`). Gates on the declarer's active persona being the area's
  effective owner (`locations.services.effective_owner_for_area`: own persona, or an
  org they lead via `is_org_leader`), then defers to
  `areas.elevation_services.declare_elevation`'s own eligibility re-check (held
  BUILDING-level descendants + the area's ORDER stat against the authored
  `AreaElevationRequirement` row for the area's next level) inside one transaction.
  Kwargs: `area_id`, optional `organization_id` to charge that org's treasury instead
  of the declarer's own purse (mirrors `events._resolve_grandeur_source`, gated on
  `can_spend_treasury`);
  `currency.py` (#1909) — the physical-cash face of the currency ledger, all
  `target_type=SELF`/`SINGLE`, `category="items"`: `WithdrawCoinsAction` (key
  `"withdraw_coins"`) mints a loose-coin cache via `mint_loose_cache`;
  `DepositCoinsAction` (`"deposit_coins"`) redeems any coin instrument (a loose
  cache or one of the six grand coins) back into the purse via
  `redeem_instrument` — deposit is redemption regardless of denomination;
  `GiveCoinsAction` (`"give_coins"`) hands coppers straight to a co-located
  recipient's purse via `transfer`. Telnet's `CmdGive` swaps to this action
  (instead of `GiveAction`) when the item-name text parses as money via
  `world.currency.constants.parse_coppers`. Alongside `PutInAction`/
  `TakeOutAction` in `items.py`: `StealAction` (`"steal"`) — the deliberate
  ownership-gate bypass wrapping `flows.service_functions.inventory.steal`,
  gated by `CanStealPrerequisite` (visibility = eligibility, delegates to the
  target-side `steal_permitted` predicate the service re-checks); the telnet
  `withdraw coins <amount>` grammar rides the existing `CmdWithdraw` (the
  `withdraw` command key was already spoken for by `TakeOutAction`) rather than
  a colliding new command. `SetContainerPolicyAction` (`"set_container_policy"`)
  — owner-only container access-policy set, wrapping
  `flows.service_functions.inventory.set_container_policy`. New telnet
  commands in `src/commands/currency.py`: `CmdDeposit` (`deposit <item>`),
  `CmdSteal` (`steal <item>` / `steal <item> from <container>`, mirrors
  `CmdGet`'s two grammars but always dispatches `StealAction`), `CmdSecure`
  (`secure <container>=<open|friends|owner_only>`).
  `evidence.py` (#1825) — the accusation counter-play's evidence verbs, all thin over
  `world.justice`: `GatherEvidenceAction` (`gather_evidence`) / `DisposeEvidenceAction`
  (`dispose_evidence`) wrap `justice.evidence` (Skulduggery checks; gather mints a real
  ItemInstance); `StartFrameJobAction` (`start_frame_job`) wraps
  `justice.frame_jobs.start_frame_job` (Workshop-of-Iniquity-gated FRAME_JOB project,
  consent-checked at start and re-checked at completion);
  `ProduceCaseEvidenceAction` (`produce_case_evidence`) / `ExamineEvidenceAction`
  (`examine_evidence`) wrap `justice.case_file` (authority-gated production; Scrutinize
  Evidence vs the stored tamper roll). All resolve plain-int `evidence_id`/`secret_id`
  kwargs themselves (REST shape). Telnet: `CmdEvidence` (`evidence <subverb>`) +
  `CmdFrame` (`frame`), `src/commands/social/evidence.py`/`accusations.py`.
  `accusations.py` additionally carries the #1825 counter-play social verbs:
  `SmearAction` (`smear_accusation`, wraps `secrets.gossip.plant_smear` — the one-move
  L1 smear; telnet `gossip smear`), `RefuteAccusationAction` (`refute_accusation`,
  consentless defense; telnet `accuse/refute`), `DenounceFramerAction`
  (`denounce_framer`, the consent-gated backfire over `justice.denounce`; telnet
  `accuse/denounce`). `investigation.py` gains `StartInvestigationAction`
  (`start_investigation`) — the first player start surface for RESEARCH projects:
  at an active LAB, from a held RESEARCH clue or held frame evidence; telnet
  `search start [<#>]`.
  `movement.py` (#2163) — alongside the existing `GetAction`/`DropAction`/`GiveAction`/
  `TraverseExitAction`/`HomeAction`, the "go there" auto-walk pair: `TravelAction`
  (key `"travel_to"`, `target_type=SINGLE`) computes a route via
  `world.areas.positioning.travel.find_route()` (cross-Area, public-rooms-only,
  hop-capped frontier-batched BFS over the room exit graph — #2223, ADR-0120)
  and paces one hop per `hop_delay_seconds` via
  `server.reactor_timers.delay()`, reusing `check_exit_traversal`/`traverse_exit` per hop
  so room-state broadcasts match a manual walk; a per-caller
  `.ndb.active_travel_token` makes re-dispatch/cancellation safe — a stale
  scheduled callback no-ops instead of moving the player unexpectedly.
  `StopTravelAction` (`"stop_travel"`, `target_type=SELF`) cancels the pending
  `.ndb.active_travel_task` and clears the token. Shared by telnet `CmdTravel`
  (`travel <name>` / `travel stop`, `src/commands/travel.py`) and the web "Go
  there" buttons on the scene browser + presence panel. **Portal branch (#2222,
  ADR-0121):** `TravelAction.execute()` calls `_try_portal_travel` FIRST — when
  `world.magic.services.portal_travel.portal_route()` finds an eligible
  (known travel-mode Technique, origin anchor, destination anchor) triple, it
  commits instantly via `perform_portal_travel()` (anima debit, broadcasts,
  `move_object`) and returns, skipping `find_route()`/hop-pacing entirely;
  `None` falls through to the walking path unchanged.
  `situations.py` (#1895/#2865, `category="gm"`, both `target_type=SELF`, both gated
  `MinimumGMLevelPrerequisite(GMLevel.JUNIOR)` since both mint live `ChallengeInstance`
  rows per ADR-0091): `SetSituationAction` (key `set_situation`) instantiates a whole
  authored `SituationTemplate` at `actor.location` via `instantiate_situation`;
  `PlaceChallengeAction` (key `place_challenge`, #2865) places ONE authored
  `ChallengeTemplate` against a GM-named target object via the pre-existing
  `instantiate_challenge`, minting a standalone `ChallengeInstance`
  (`situation_instance=None`) — the lightweight path #2857's SENIOR gate on
  `InvokeCatalogCheckAction` left missing. Kwargs: `challenge_template_id`,
  `target_object_name`, and mutually exclusive `edge_reason`/`setback_reason`, which
  persist as `ChallengeInstance.severity_adjustment_tenths`/`adjustment_reason` (DB-constrained
  to exactly one `DIFFICULTY_BAND_STEP` either way, reason required). The whole placement
  runs in one `transaction.atomic()`. Band-shift resolution + bounds live in
  `actions/definitions/gm_shift.py`, shared with `InvokeCatalogCheckAction` — do NOT
  re-derive them. Telnet for both is `commands/setsituation.py`.
  `portals.py` (#2222, `category="magic"`) — the anchor-lifecycle pair, kept out of
  `movement.py`: `InstallPortalAnchorAction` (key `"portal_anchor_install"`,
  `target_type=SELF`) installs a `PortalAnchor` of a given `kind` in the actor's
  current room (owner/tenant standing + flat `settings.PORTAL_ANCHOR_INSTALL_COST`
  copper debit, wraps `install_portal_anchor`); `DissolvePortalAnchorAction`
  (`"portal_anchor_dissolve"`) soft-deletes one (owner-gated, no refund, wraps
  `dissolve_portal_anchor`) — resolves an explicit `anchor` kwarg (int pk or
  instance) or auto-resolves the room's sole active anchor, failing loud rather
  than guessing when a named id doesn't resolve. Module helper `anchors_in_room()`
  is shared with telnet `CmdPortalAnchor` (`portal/install <kind>=<name>` /
  `portal/dissolve [<kind>]`, `src/commands/portals.py`).
  `social.py` (#2183, ADR-0113) — `EntranceAction` (key `"entrance"`) gains a
  technique-driven path: `execute()` branches on a `technique_id` kwarg to
  `_execute_technique_entrance`, which mirrors `CastTechniqueAction.execute` (scene/
  persona/technique/target resolution, soulfray gating) but routes the outcome through
  a deferral matrix instead of a flat success/failure — a technique cast IS the
  entrance's check (one roll, not two), so flourish/disposition/the Dramatic Moment
  Suggestion (see `world/magic/CLAUDE.md` "Dramatic Moment Suggestion") fire whenever
  the real success level becomes known: immediately (inline resolution), at combat
  round resolution (hostile, `CombatRoundAction.from_entrance`), or at consent-accept
  (`SceneActionRequest.originated_as_entrance`). Reached via telnet `enter
  <technique>[=<target>]` and the web `EntranceTechniqueAttachment` popover, both via
  `action.run()`; `dramatic_moments.py`'s `ConfirmDramaticMomentSuggestionAction` /
  `DismissDramaticMomentSuggestionAction` (account-authorized, mirroring
  `events.py`'s host-lifecycle actions) close the recognition loop a qualifying
  entrance opens. Confirming a suggestion tags through `create_dramatic_moment_tag`, so the tag rules
  hold there too: nobody tags a character she plays ("You cannot tag a moment for your own character."),
  and a worn payer refuses the tag before it is written. `endorsements.py` carries the pose endorsement
  family (#5327): `PoseEndorseAction` (a pick on a pose that named no resonance commits at once and waits
  for the poser; typed again with another resonance, telnet changes it), `AnswerPoseProposalAction`
  (`"answer_pose_proposal"`, the poser's accept or decline) and `WithdrawPoseEndorsementAction`
  (`"withdraw_pose_endorsement"`, the endorser takes her own back until settlement); the last two are
  registered. Telnet reaches them through `endorse pose|accept|decline|withdraw`; a GM or staff member
  answering someone else's pick is the web's `.../accept/` and `.../decline/` only.

  **GM prompt narration (#4101).** `communication.py`'s `EmitAction`/`PemitAction`
  (keys `"emit"`/`"pemit"`) accept an optional
  `gm_prompt_id` kwarg (telnet `emit/prompt <id> <text>` / `pemit/prompt <id>
  <name>[,<name>...]=<text>`, the web `GMPromptViewSet.narrate` dispatch): when
  present, `NarratesOwnPromptPrerequisite` gates it to the prompt's addressed GM
  (or staff), and `execute()` links the created Interaction back to the prompt via
  `world.gm.prompt_services.link_prompt_narration`. `dramatic_moments.py`'s
  `DismissGMPromptAction` (key `"dismiss_gm_prompt"`) closes a narration-kind
  prompt the same way `DismissDramaticMomentSuggestionAction` closes a
  `dramatic_moment` one, but addressed-GM-or-staff gated instead of scene-GM/
  owner/staff. Both back the telnet `gm prompts` / `gm prompt
  send|dismiss|done` namespace (`commands/gm_ops.py`, see `src/commands/CLAUDE.md`)
  and the web `GMPromptViewSet` (`world/gm/views.py`). See `docs/systems/scenes.md`'s
  "GM narration of mechanical events" section and ADR-4101 for the full model.

  **GM standoff actions (#4354).** `gm_standoff.py` holds five account-authorized REGISTRY
  actions (actor may be None; pass `account`): `GMStandoffConfirmAction`/`HoldAction`/
  `OverrideAction` (keys `gm_standoff_confirm`/`_hold`/`_override`, kwargs `prompt_id`, and
  `reason` for override) resolve a `STANDOFF_CAUSE` prompt through
  `world.standoffs.services.proposals.resolve_proposal`, gated to the addressed GM or staff;
  `GMStandoffMoraleAction` (`gm_standoff_morale`, kwargs `group_id`, `direction`, `reason`)
  wraps `shift_group_morale` and announces the room line; `GMOpenStandoffAction`
  (`gm_open_standoff`, kwarg `encounter_id`) opens a standoff before round one. The last two
  are gated to the encounter scene's GM or staff. Web: `GMPromptViewSet` confirm/hold/override
  and `CombatEncounterViewSet` `standoff-morale`/`open-standoff`; telnet `gm prompt
  confirm|hold|override` and `gm standoff shake|steady`.

  **Battle-front composition (#2225):** `_execute_technique_entrance` calls
  `_resolve_battle_context(actor_sheet, scene)` before dispatching. When the
  actor is an active `BattleParticipant` stationed at a `BattlePlace` whose
  battle's scene matches the current scene, the hostile-seeded encounter is
  bound to that `BattlePlace` (via `_maybe_bind_battle_encounter`, called
  inside `_dispatch_entrance_cast` where `cast.encounter` is in scope) and the
  place-encounter-outcome trigger is installed — composing #2183's entrance
  path with #2008's front-stationing gate. When the place already has an open
  encounter, the cast feeds it (via `_feedable_encounter`); no binding needed.
  The stationing check stays in the action layer (ADR-0010); `world.combat`
  never imports from `world.battles`. Non-battle, unstationed, and
  scene-mismatch cases fall through to the normal entrance flow unchanged. The
  benign PENDING path does not get battle binding — the accept-time resolver
  (`resolve_accepted_cast`) has no battle context; a benign intervention seats
  in an existing encounter via `_feedable_encounter` if one exists.

  **Dissolution is a soft-delete**: `perform_dissolution` sets `RoomFeatureInstance.dissolved_at`
  (nullable DateTimeField) rather than deleting the row. The `.active()` queryset manager
  excludes dissolved instances. SANCTUM-anchored threads are soft-retired (`retired_at`) on
  dissolution, never deleted. The `one_personal_per_character_sheet` DB UniqueConstraint on
  `SanctumDetails` was removed (cross-table partial-unique limitation); one-personal-per-founder
  enforcement now lives in the service layer (excluding dissolved rows). Re-sanctifying the
  same room after dissolution is a deferred follow-up.

  `items.py`'s `UseItemAction` (#4187) — a cosmetic use on another player's character
  whose makeover consent resolves to `ConsentOutcome.ASK` is not a refusal: `use_item`
  raises `MakeoverRequiresConsent` before any charge, and `execute()` records a
  `MakeoverConsentRequest` via `world.items.services.makeover_requests.offer_makeover`
  and answers with the offer line. The `_UseTarget` prerequisite still refuses only a
  `REFUSE` outcome, so the menu shows Use as available when the answer is "ask". The grant
  path (`respond_to_makeover_request`) re-enters this same `execute()` with the accepted
  row as the `makeover_consent` kwarg (internal only; the typed menu wire rejects unknown
  keys), so reach, charges and the technique preflight are re-checked at grant time.
  `perception.py` — `LookAction` (key `"look"`), `GlanceAction` (key `"glance"`, #5403) and
  `LookAtItemAction` (key `"look_at_item"`) are the shared examine seam for telnet `CmdLook` /
  `CmdGlance` and the web examine-on-click dispatch. `LookAction` and `GlanceAction` accept a
  `target_persona_id` kwarg alongside `target` (an ObjectDB pk, used by the room-objects panel),
  resolved via `target_resolution.resolve_persona_pk_to_character` (#4030): the persona menu
  dispatches this way, so it works on a masked persona. A persona id is answered only for the
  persona being worn, unless the actor is that character, is staff, or has a `PersonaDiscovery`
  linking the two (`target_resolution.persona_answers_for`, #5403; the persona menu asks the same
  function). Every refused target, absent, concealed or an unanswered persona, gets the one message
  `LOOK_NOT_VISIBLE_MESSAGE` (`actions.constants.CANNOT_SEE_THEM_MESSAGE`), which never names the target.
  **An action does not reach a character through a face not worn now (#5403).** `Action.check_availability`
  asks `persona_answers_for` for every kwarg named in `Action.persona_target_kwargs` (default
  `target_persona_id`; `challenge`, `identify`, `sense_mood` and `rally` add an integer `target`,
  which the persona menu sends as a persona id) and, on a face not worn,
  refuses with that one line and no other reason. It runs first in `run()`, the persona menu and the
  availability reads, and `_dispatch_scene_adaptive` asks it too because a round declaration skips
  `run()`. An action with its own line for somebody elsewhere (`identify`, `challenge`,
  `sense_mood`, `rally`, `send_away`) overrides `Action.persona_not_worn_refusal` and answers with
  that line, so the two cannot be told apart. The scene's REST request, cast and boon-options endpoints (`world.scenes.action_views`)
  never reach `run()` either and ask it before they read the character behind a target. A new action that takes a persona id needs nothing; one that reads a persona id under
  another kwarg name adds that name to `persona_target_kwargs`. `issue_org_task` empties the set,
  because a task acts on a face's standing and its mark need not be present. The organisation
  invite, promote, demote and expel actions, `charm_asset`, `invite_to_voyage` and `dreamwalk`
  empty it because the shared line would differ from what they say of a person who is not there:
  each asks `face_reaches` itself and answers with its own absent-person reply. An action may empty it
  only if nothing the actor gets back (a message, a refusal, a row it lets them read) ties the face
  aimed at to the character behind it. `mint_accusation`, `smear_accusation`, `start_frame_job` and
  `coerce` empty it too, because they act on the persona named (owner ruling 2026-12-07: "It needs
  to target the *persona*"): the secret they mint records that face (`Secret.subject_persona`) and
  every reader names it, the frame job compares faces, and leverage is over the face its secret is
  about (`has_leverage`, `world.scenes.services.same_face_for`). See `docs/systems/secrets.md`. A resolved character (telnet resolves a
  typed name first, see `world.scenes.name_search`) is never checked here. Not covered: kwargs that
  name a role other than "who the action is aimed at" (`persona_id` for the actor's own face,
  `sender_persona_id`, `holder_persona_id`, `mentor_persona_id`, `tenant_persona_id`,
  `npc_persona_id`, `invited_by_persona_id`, `on_behalf_of_persona_id`), a missive's `recipient_persona_id` (a letter is addressed to a
  face, `world.messengers`) and `give`'s `recipient_persona_id`, which checks the worn face itself and
  answers with its own neutral line.
  **A look at a character with a sheet (#5403)** asks reactions first (`gather_examine_extras`,
  so a cancelled examine rolls nothing), then rolls once where there is something to reveal
  (`forms.services.looks.look_reveal`; a cast sight that is up replaces the roll), composes the
  parts (`CharacterState.appearance_parts`), adds what a sight reads
  (`magic.services.sight_reading.read_with_sight`), sends `character_look` and `sights` as data,
  and uses up the cast sights. A look at yourself, or by staff, shows what the sight reads and
  leaves the sights up. **A glance** emits EXAMINE_PRE alone (`emit_examine_pre`), shows
  the details box and health, never rolls and never uses a sight up. Room entry never rolls.
  Any other target renders `target_state.return_appearance(...)` (the flows-layer base
  description, post concealment gate and dreamside swap). Every look makes one call to
  `actions.definitions.examine_extras.gather_examine_extras(actor, target)` —
  the single aggregation seam for every examine-time display extra: the
  EXAMINE_PRE/EXAMINED reactive event pair (cancellable — a cancelled examine
  returns an empty message), reactive-scar sections, ranking displays,
  captivity status, board postings, catering history, crafted provenance, and
  (for a room target) the functionaries line, notice-board hint, and the
  looker's own pursuit-heat line. `LookAtItemAction._render_item()` appends
  the item-scoped provenance/catering subset for drilled worn/container looks.
  See ADR-0213 — this replaced a typeclass-hook path
  (`ObjectParent.at_examined`/`return_appearance` in `typeclasses/mixins.py`,
  and `Room.return_appearance` in `typeclasses/rooms.py`) that had zero live
  callers, since real play always rendered through this action layer instead.
  `missives.py` (#3289) - five REGISTRY actions, all `target_type=SELF`, `category="social"`,
  thin over `world.messengers.services` (`MissiveError.user_message` as the failure message):
  `send_missive` (`body`; `recipient_persona_id` or `recipient_name`; optional
  `sender_persona_id`, `coin_amount`, `item_ids`/`item_names`, `method_id`), `reply_missive`
  (`missive_id`, `body`, same optional kwargs; answers the other side of the original),
  `read_missive`, `accept_missive` and `refuse_missive` (`missive_id`). The actions own what the
  services leave to callers: the sending face must be one of the actor's own non-system
  personas, the recipient must be addressable, and every `missive_id` goes through
  `get_visible_missive`. The send line is the same whether or not a block suppresses the
  letter. Shared by telnet `CmdMissive` (`commands/missives.py`) and the web dispatch.

## SCENE_ADAPTIVE Backend (#1351)

`ActionBackend.SCENE_ADAPTIVE` is a fourth dispatch backend (alongside CHALLENGE, COMBAT, REGISTRY)
for actions that work in **and** out of a combat round — such as technique casts. The canonical
implementation is `CastTechniqueAction` (`actions/definitions/cast.py`, key `"cast_technique"`).

### Dispatch flow (`_dispatch_scene_adaptive` in `player_interface.py`)

1. **Anti-spam check** — `commands.pending_actions.check_anti_spam(sheet_pk, anti_spam_seconds)`.
   If a cooldown remains, raises `ActionDispatchError(ANTI_SPAM_COOLDOWN)`. The cooldown length
   comes from `get_scene_round_defaults_config().anti_spam_seconds`.
2. **Registry lookup** — key resolved from `ref.registry_key`.
3. **Round context branch** (when `ctx` is not None):
   a. Call `action_obj.round_declaration(ctx, **run_kwargs)`. If the context's `is_declaration_open`
      is True and a `(PlayerAction, decl_kwargs)` tuple is returned, record the declaration and return
      `deferred=True` immediately (STRICT combat round path).
   b. Otherwise call `ctx.is_repeat_blocked(sheet, ref, target_persona)`. If True, raise
      `ActionDispatchError(ROUND_REPEAT_BLOCKED)`.
4. **Immediate execution** — `action_obj.run(actor, **run_kwargs)`.
5. **Side-effects** (only when `result.success`):
   - `mark_acted(sheet_pk)` — records the timestamp for the anti-spam floor.
   - `ctx.record_immediate_action(sheet, ref, target_persona)` — writes the POSE_ORDER ledger row and
     advances the quorum when `mode==POSE_ORDER`.

### `Action.round_declaration` hook (`base.py`)

Default returns `None` (always immediate). Override to declare into a round:

```python
def round_declaration(self, ctx: Any, **kwargs: Any) -> tuple[PlayerAction, dict[str, Any]] | None:
    ...
```

`CastTechniqueAction` returns a `(PlayerAction, decl_kwargs)` tuple when `ctx` is a
`CombatRoundContext` (so `cast` inside combat declares into the combat round), and `None` otherwise
(immediate execution in social scene rounds).

### Anti-spam floor + pending-cast store (`commands/pending_actions.py`)

In-memory (no DB) transient stores:

- `check_anti_spam(sheet_pk, seconds) -> float | None` — remaining cooldown or None.
- `mark_acted(sheet_pk)` — records the timestamp.
- `PendingCast` dataclass — stores `(technique_id, target_persona_id, kwargs)` for soulfray-gated
  re-dispatch.
- `register_pending(sheet_pk, pending)` / `pop_pending(sheet_pk)` / `peek_pending(sheet_pk)` —
  manipulate the pending cast store for the `SoulfrayPendingHandler` offer flow.

### `CastTechniqueAction` (`actions/definitions/cast.py`)

Key: `"cast_technique"`. Resolves a standalone technique cast via `request_technique_cast`
(`world.scenes.cast_services`). Soulfray consent gate:

- The combat gate (`_combat_soulfray_gate`) and the scene pre-flight price the cast with
  `soulfray_warning_for_cast`, so a cast that costs more anima than she has is warned about
  the stage its shortfall would reach (`SoulfrayWarning.anima_shortfall`, `shortfall_line`,
  #5397); the message adds `shortfall_line` before the stage description.
- When `get_soulfray_warning` is non-None and `confirm_soulfray_risk=False`, the action registers a
  `PendingCast` and returns `success=False` — the dispatcher does NOT record anti-spam or advance the
  pose-order quorum. The actor is prompted to `accept soulfray` or `decline soulfray` (handled by
  `SoulfrayPendingHandler` in `world/magic/offer_handlers.py`).
- When `confirm_soulfray_risk=True` (set by the offer-accept path), the cast proceeds immediately.

## Prerequisites

`get_prerequisites()` is **load-bearing** — `run()` calls `check_availability()`
against all returned prerequisites after enhancements are applied and before
`execute()` is ever reached. A non-empty list is a hard gate, not advisory.

### Two built-in gates run BEFORE `get_prerequisites()`

`check_availability()` (`base.py`) consults two central, built-in gates ahead of
any action-specific `Prerequisite` — neither is opted into per-action; every
action gets both automatically:

1. **The dead gate (#2287)** — `Action._dead_gate_reason(actor)`. A dead actor
   is refused on every action key except `DEAD_ALLOWED_ACTION_KEYS`
   (`actions/constants.py` — the ghost-interlude spectator/off-ramp whitelist:
   `look`, `emit`, `pose`, `wake`, `retire`, `death_kudos`, …).
2. **The offscreen-act gate (#3412, ADR-0246)** — `Action._offscreen_gate_reason(actor)`,
   consulted only when the dead gate above did NOT already refuse. Delegates to
   `actions.offscreen_gate.offscreen_act_state(sheet, action_key)`: for the
   narrow set of "2.5 acts" in `OFFSCREEN_ACT_KEYS` (journal entries, character
   goals, persona swaps, proclamations), a character in a degraded lifecycle
   state (CAPTURED, unconscious, DEAD, RETIRED, UNKNOWN) gets ROUTED (refusal
   naming a rescue channel) or BLOCKED instead of ALLOWED. Every other action
   key resolves ALLOWED without a lifecycle read at all — see ADR-0246 for why
   this extends the dead gate's choke point rather than building a second one.

Both gates append to the same `failures` list `check_availability()` builds
before `get_prerequisites()` ever runs, so a refusal from either reads as an
ordinary unmet-prerequisite failure to every caller (web dispatch and telnet
alike) — no separate error path to special-case.

### kwargs-via-context convention

`check_availability()` receives `context={"kwargs": context.kwargs, "scene_data": sdm}`.
Prerequisites that need to inspect action-specific kwargs (e.g., the `item` kwarg
on `UseItemAction`) read them from `context["kwargs"]`:

```python
item_obj = (context or {}).get("kwargs", {}).get("item")
```

This lets a prerequisite see a second target or any other kwarg without being
coupled to the action's kwarg names by the base class.

### Prerequisite implementations (`prerequisites.py`)

- **`StaffOnlyPrerequisite`** — actor's account must be staff.
- **`BuildWarrantPrerequisite`** (#3477) — staff bypass (same check/message as
  `StaffOnlyPrerequisite`), else requires an `AreaBuildGrant` (`world.gm.models`)
  covering EVERY target the action DECLARES via its `targets` tuple of
  `(kind, kwarg_name)` pairs (fix round 2) — the grant's own area or an
  `AreaClosure` ancestor (subtree descent), `max_level` at or above the level
  checked. Resolution reads ONLY declared kwargs (dispatch passes raw client
  kwargs through `execute(**kwargs)`, which ignores extras — an undeclared
  `area_id` must never be what the warrant checks), all present targets must
  pass (two-place actions like `staff_move_room` check source AND destination),
  and a present-but-unresolvable target refuses. Kinds: `"area"` (act ON the
  area — level is the area's OWN level, maxed with the `level_param` kwarg
  when set, so remove/promote/reclassify respect the ceiling), `"parent"`
  (create-child — level is the incoming child's `level_param` kwarg),
  `"room_container"` (dig into — fixed `AreaLevel.BUILDING`), and the
  row-anchored kinds (`"room"`/`"exit"`/`"place"`/`"line"`/`"emit"`/
  `"variant"`/`"room_clue"`/`"clue_trigger"`/`"anchor"`, all BUILDING) which
  resolve through the row's own FK chain. Nothing declared/resolved ⇒ behaves
  exactly like `StaffOnlyPrerequisite` (keeps root-area creation and
  generic-pool emits staff-only). The room-creating verbs (dig, batch dig,
  duplicate — `warrant_adds_rooms`, with `warrant_rooms_count_param` for
  batch's `count`) additionally answer the warrant's third question via
  `world.gm.services.has_room_budget_capacity` — `room_budget` caps TOTAL
  rooms in the grant's subtree, creator-agnostic; a move consumes none.
  Actions declare via the
  `_WorldBuilderAction.warrant_targets`/`warrant_level_param` ClassVars; gates
  every `world_builder.py` action except `author_clue`; read side is
  `world.gm.services.has_build_warrant`.
- **`HasCharacterSheetPrerequisite`** — actor has an attached `CharacterSheet`.
- **`HoldsItemPrerequisite`** — actor holds the `item` kwarg.
- **`ItemUsablePrerequisite`** — item template has `on_use_pool` (is usable); consumables
  must have charges remaining. Delegates to `ItemTemplate.is_usable`.
- **`OnUseTargetPrerequisite`** — enforces `ItemTemplate.on_use_target_kind`: null ⇒
  self-use only (external target rejected); set ⇒ requires a target of that kind,
  reachable and visible. Visibility (`_is_visible_to`) now delegates to the real
  perception/concealment seam, `can_perceive` (`world.conditions.services`, #1225) —
  see ADR-0083 for the OOC unseen-observer transparency guarantee it composes with.
- **`CanStealPrerequisite`** (#1909) — reads the `target` kwarg via the
  kwargs-via-context convention, resolves its `ItemInstance`, and delegates to
  `flows.service_functions.inventory.steal_permitted` (visibility = eligibility;
  the `steal` service re-checks the same predicate at execution time).
- **`ChallengeTargetPrerequisite`** (#4030, `definitions/duels.py`), delegates to
  `challenge_refusal(actor, target)`, the one check `ChallengeAction.execute()` used to
  run inline; now both the prerequisite and the persona menu call it, so a challenge
  item never shows as available when `run()` would refuse it. When the target's master
  switch or a block closes the challenge, the refusal is the one `not_receptive_refusal`
  sentence and the menu leaves the item out (`challenge_is_closed`, #5412).
- **`IsGuidePrerequisite(or_gm=False)`** (#4418) - the acting account is an active `GuideProfile`
  (staff bypass). `or_gm=True` also admits any `GMProfile`, for the verbs both use
  (`answer_npc_loan`, `request_npc_borrow`). The account is the one puppeting the actor, so a
  Guide acting from a lent NPC is still the Guide.
- **`RunsScenePrerequisite(only_with_scene_id=False)`** (#4418) - the account runs the scene the
  tool acts on. With a `scene_id` kwarg: staff, the scene's GM or a co-owner
  (`can_create_encounter_for_scene`), wherever the actor stands (a GM's web panel dispatches as
  whatever character they are browsing, who may be nowhere near). Without one it is
  `IsSceneGMPrerequisite` (the active scene at the actor's location);
  `only_with_scene_id=True` lets a call with no scene through (the owner taking back a standing
  loan). `resolve_gm_scene` is the shared scene lookup.
- **`GuardAllyPrerequisite`** (#4030, `definitions/rounds.py`), delegates to
  `_resolve_guard_and_ally(actor, ally_name=..., ally_persona_id=..., no_ally_message=...)`,
  shared by `SuccorAction`/`InterposeAction`'s `execute()` and their prerequisite. Resolves
  the ally by `ally_persona_id` (the persona menu's shape, which still works under a mask)
  or, for telnet, by the typed `ally_name`, which finds the ally by the face worn and never by
  the real key of a masked character (`rows_named`, `world/scenes/name_search.py`, #5403).
- **`SocialConsentPrerequisite`** (#5412, ADR-5412-A), returned by
  `_SocialTemplateAction.get_prerequisites()`. Reads `target_persona_id` from the
  kwargs-via-context convention and asks `world.scenes.action_services.social_action_closed_to_sender`,
  the same decision the request service asks, so `Action.run()` refuses a closed social action
  with `<target> is not receptive.` (a contested template with no consent group reads "That
  action can't be used on a player character yet."). It passes when no target is named or the
  target persona does not resolve.

## Persona Menu (#4030)

`GET /api/actions/characters/<character_id>/personas/<persona_id>/menu/`
(`actions:persona-menu`, `PersonaMenuView` in `views.py`, `IsCharacterOwner`-gated) answers
"what can this character do to that persona right now, and if not, why": the server-side
source for the frontend's right-click persona menu (`frontend/src/scenes/components/PersonaMenu.tsx`),
and the model for any later per-target menu (items, room objects, exits).

- **`persona_menu.py`**: `build_persona_menu(actor, persona) -> PersonaMenu` composes the
  menu in four groups (`PersonaMenuGroupKey` in `constants.py`: perception, conflict, scene,
  social). A self-target gets only Look plus a notice that nothing here targets yourself; an
  empty group carries its own `empty_state` line (e.g. "Scene actions ... show here once a scene
  is running") instead of vanishing silently. `_targeted_scene_actions` drops, without a word,
  each social template action that the clicked persona's consent settings close to the viewer
  (`social_actions_closed_to_sender`, read once per consent group) and the four Boon asks, which
  the menu cannot send (no payload; issue #5430). The decision reads the face the target is
  wearing, not the persona id in the URL, so the list is the same whichever of a character's
  faces a client names. Consent is the one cause that removes an item
  without a reason, because a reason would state the target's private setting (ADR-5412-A); an
  item unavailable for any other reason still shows its reason. A viewer with no face in play is
  listed no social action.
- **`types.py`**: frozen dataclasses `PersonaMenu`/`PersonaMenuGroup`/`PersonaMenuItem`, next to
  `ActionAvailability`. Each item's `available`/`reason` **is** the result of calling the
  underlying action's `check_availability()` (via `get_action(key).check_availability(...)`,
  see `_registry_item`): the menu never re-derives its own yes/no rule, and a shown reason is
  always the same text a failed dispatch would return.
- **One check, two callers.** Any inline check an `execute()` used to run before this feature
  moves into a `Prerequisite` the day that action joins the menu (see `ChallengeTargetPrerequisite`
  and `GuardAllyPrerequisite` above). This is the load-bearing rule behind ADR-4030: a menu is
  composed from prerequisites, never a parallel gate that can drift from `run()`.
- **`target_resolution.py`**: `resolve_persona_pk_to_character(persona_id)`, the one
  persona-to-character hop, since every web surface names a persona (which may be a mask) while
  registry actions act on the character underneath. Shared by Look (`target_persona_id`),
  Identify, Challenge (`target`) and the scene guard actions (`target_persona_id`); each caller
  still runs its own perception/consent/presence checks afterward, so resolving never grants
  anything by itself.
- **Won-over NPC items (#4091).** In the SCENE group, "Send away" (`send_away` key,
  `definitions/allegiance.py`) and "Take into service" (`charm_asset` key,
  `definitions/charm_asset.py`) target a persona the actor holds an allegiance hold over
  (charmed, turned, or calmed). Both gate on the one shared predicate,
  `world.npc_services.allegiance.actor_holds_sway_present`, that telnet's `sendaway`/`retain`
  and the won-over digest row's own flags also consult, so the menu, telnet, and the digest
  never disagree about whether the hold is still live and the actor is still in the room.

## Playing the cast (#4418, ADR-4418)

GMs and Guides play Story NPCs; the actions are web tools over services, with no telnet verb
(a Guide plays a lent NPC with the usual character switch).

- **Lending** (`definitions/npc_lending.py`): `offer_npc` (`roster_entry_id`, `guide_account_id`,
  `scene_id`; `RunsScenePrerequisite`), `take_back_npc` (`loan_id`;
  `RunsScenePrerequisite(only_with_scene_id=True)`), `answer_npc_loan` (`loan_id`, `accept`) and
  `request_npc_borrow` (`roster_entry_id`; both `IsGuidePrerequisite(or_gm=True)`). They call
  `world.roster.services.npc_lending` and report its `NPCLendingError.user_message`.
- **Cast tools** (`definitions/npc_cast.py`), all `RunsScenePrerequisite`, all taking `scene_id`:
  `voice_crowd` (`opponent_ids`, `name`), `describe_crowd` (`opponent_ids`, `name`,
  `description`; renames the crowd's voice) and `place_npc_in_scene` (`roster_entry_id`; a real
  move through the move hooks; templates and others' NPCs are refused). The services own the
  rules (`crowd_voice`, `npc_placement`).
- **`mint_story_npc`** (`definitions/gm_npcs.py`) takes `as_template`.
- **NPC actors on PCs.** `player_interface` does not offer whoever plays a Story NPC a contested
  social template that lacks `resist_check_type` or `consent_category`; the scenes service refuses
  it too. A player's consent settings are skipped for a Story NPC's action only in a category not
  `refusable_from_npcs` (`social_actions_closed_to_sender`, #5412); a block or IC mute still
  closes it. Resolution is `actions.services.start_resisted_action_resolution`: the
  PC rolls, the NPC never does. Flow and rules: `docs/systems/scenes.md`, `docs/systems/checks.md`.
- **NPC-ness is the character's.** An action that needs "is this a PC" calls
  `world.roster.services.activity.is_player_character` / `is_story_npc`, never `db_account`
  presence or "someone is playing it". `Character.active_account` is the borrower while an NPC is
  lent, so owner checks use `RosterEntry.created_by_account`.

## Adding a New Action

1. Create a new class in the appropriate `definitions/` file (or create a new file)
2. Subclass `Action`, set `key`, `name`, `icon`, `category`, `target_type`
3. Override `execute(actor, context, **kwargs)` with the action's logic
4. Override `get_prerequisites()` if the action has prerequisites — these are enforced
   by `run()` before `execute()` is called; read extra kwargs via `context["kwargs"]`
5. Add the action instance to `_ALL_ACTIONS` in `registry.py` — **also add its
   key to `expected_keys` in `actions/tests/test_base.py`**
   (`ActionRegistryTests.test_all_expected_actions_registered` is an exact-match
   assertion; a new Action without the corresponding key addition fails it).
   This test lives in CI's backend-shard-3, not necessarily the shard your
   edited app runs in — running only your new test module passes locally, so
   run the whole `actions` suite (`arx test actions --sqlite`) after adding an
   Action or telnet command, not just your new module.
6. Write its journey (#3657): a test in `integration_tests/` that types the telnet line
   through the handler or sends the web dispatch (`JourneyCase.telnet` / `.web`) and
   asserts what the player was told and what the rows hold. A unit test in `tests/`
   is for a shape no journey can reach (a prerequisite's branch, an effect handler's
   internals), never a second copy of the player path: the ledger
   `docs/testing/ledger/actions.csv` records which `tests/` modules were folded into
   the journeys and removed (tranche 6 began with the covenant, org vault, market
   sale, event, coin, trade and condition modules; tranche 7 took the GM adjudication
   module into `integration_tests/test_refereeing_the_table_journeys.py`; tranche 8 took
   `test_items_actions` into `integration_tests/test_handling_your_things_journeys.py` and
   kept the typed-menu wire tests, `test_typed_*`/`test_staged_*`/`test_target_menu_api`/
   `test_menu_item_resolution`, as the menu's contract layer; tranche 20 took the eight
   house and staging modules, `test_gm_props_actions`, `test_assign_room_tenant_action`,
   `test_room_edit_action`, `test_room_builder_web_kwargs`,
   `test_room_tenant_prerequisite_room_id`, `test_renovation_action`,
   `test_property_grant_action` and `test_purchase_building_action`, into
   `integration_tests/test_shaping_the_house_journeys.py`, whose
   `ShapingTheHouseFromTheCanvas` sends the canvas's `room_id`/`to_room_id`/`exit_id`
   legs through `JourneyCase.web`, the same dispatch the browser uses; a room
   prerequisite's `room_id` anchoring is proved there, not by calling `is_met` by hand;
   tranche 21 took `test_door_actions`, `test_window_actions`, `test_deed_actions`,
   `test_evidence_actions` and `test_room_features` into the lock journey of
   `test_keeping_a_house_journeys.py` (a break wears the building, bars are broken
   down bar by bar), the tale, window and new evidence journeys of
   `test_minding_your_own_affairs_journeys.py` and the station journey of
   `test_keeping_what_is_yours_journeys.py`; nothing in the browser sends the door,
   window, deed or evidence keys, recorded in `docs/testing/journeys.md`; tranche 22
   took `test_companion_actions`, `test_companion_emote_action`, `test_forms`,
   `test_ship_actions` and `test_portals` into the companion, shape and ship journeys
   of `test_keeping_what_is_yours_journeys.py` (the companions view's and the forms
   view's own sends, a pose sent twice under one request id) and the portal journey of
   `test_keeping_a_house_journeys.py`; the ship and portal keys have no web caller
   either; tranche 23 took `test_mood_actions` and `test_language_actions` and all but
   one test of `test_ooc_say` and `test_language_speech` into
   `integration_tests/test_voice_and_feeling_journeys.py`; the mood and language keys
   have no web caller either),
   and a new `tests/test_<verb>.py`
   that only calls `.run()` down the happy path is the shape that gets removed next.
   Never patch the room's `msg_contents` to keep a test quiet: `secure` raised on its
   room line, after setting the policy, behind exactly that patch.
7. (Optional) Create a telnet command in `commands/` that delegates to the action

**Concurrent-PR conflict on the registry:** when several "telnet journey" PRs
land around the same time, they typically all append to the same insertion
point in `_ALL_ACTIONS` and `expected_keys` — a near-guaranteed 3-way conflict
on sync-with-main. Resolution is mechanical: keep **both** sides' appends
(concatenate the two Action lists / two key sets), never drop either — dropping
one breaks the exact-match test. Verify post-merge with `just test-fast
actions`; a failure there means a key was dropped or duplicated.

**Server-supplied kwargs never come from the client** (#3299). `SERVER_SUPPLIED_KWARGS`
(`actions/player_interface.py`, today `{"account"}`) names the kwargs only server code may set;
`dispatch_player_action` drops them from the client's kwargs before routing, which covers the
websocket `execute_action` inputfunc and REST `DispatchActionView` alike. An account-authorized
action (`actor=None`, `account=...`) gets its account from its own view (`request.user`) or
command (`self.account`) calling `.run()` directly, never through dispatch; through dispatch it
sees no account and refuses, or falls back to the actor's own account (`gm_standoff`, worship's
`gm_being_answer`). Before this, events, ceremonies, dramatic moments, GM standoff and worship
actions took whatever `account` a client sent. A new action that trusts a kwarg the server must
supply (an account, a staff flag, a resolved owner) adds the key to `SERVER_SUPPLIED_KWARGS`
and accepts only the model instance (`isinstance`), never a bare id; the
`server-supplied-kwarg-reviewer` agent checks for this.

**The web names a character by the face shown (#5403, ADR-5403-F).** A character's object id is
also their sheet id, so one sent to or taken from a browser joins a mask to its roster page.
Never put a character's id in a payload without `sheet_id_for_request` or the persona id. Every
web dispatch passes `target_resolution.web_action_kwargs` first; telnet does not. A new action
that takes a character declares how:

- `objectdb_target_kwargs`: someone in front of the actor. `<name>_persona_id` arrives as the
  character under `<name>`, and an object id the actor may not use, or for someone they cannot
  perceive, is refused with `CANNOT_SEE_THEM_MESSAGE`. `persona_ids_it_reads` names a
  `_persona_id` kwarg the action resolves itself.
- `unplaced_character_kwargs`: sheet number(s) of someone the action needs here but reads for
  itself (`train_language`'s teacher, a GM's check targets). A number the actor may not use is
  replaced by one nobody has, so the action answers its own "not found". A number that names
  somebody from anywhere (a death honoured, materials granted, a planted lie) is taken as it is:
  "not found" there would say the person is near under another face.
- `gm_gated_targets`: a GM tool whose GM gate runs before it reads a target.
- `Action.web_refusal(actor, kwargs)`: a web-only refusal for a number the generic rules cannot
  see (a wound, a cast's target).

An `ActionRef` aimed at a character under another face carries `target_persona_id`
(`named_by_face` writes it, dispatch resolves it). `look_at_item` and the use menu take a persona
id for another character's body. `web_ids_of(actor, obj)` gives the `(object_id, persona_id)`
pair for a payload that lists things and characters together. A fight's object targets
(`volatile_object_target`, `redirect_object_target`) are read by combat declarations as well as
registry actions, so `player_interface._fight_object_kwargs` checks them for every dispatch.

**`objectdb_target_kwargs` does NOT auto-resolve on the REST dispatch path** (#2163,
a real bug that shipped past all per-task tests because they mocked the dispatch
hook). `objectdb_target_kwargs: ClassVar[frozenset[str]]` (declared on e.g.
`TraverseExitAction`, `items.py`'s several actions) is consumed **only** by the
websocket `execute_action` inputfunc's `_resolve_registry_kwargs`
(`server/conf/inputfuncs.py`) — and even there, only for kwargs whose wire key ends
in `_id` (`key.endswith("_id") and key[:-3] in objectdb_targets`), so the kwarg must
be named `<field>_id` (e.g. `target_id`), not the bare field name. The REST dispatch
path (`dispatch_player_action` → `_dispatch_registry`,
`actions/player_interface.py`) does **no** resolution of a raw object id: after the
checks above it passes the id straight to `action_obj.run()`. If your action takes an ObjectDB-typed
kwarg and is dispatched from the web via `useDispatchPlayerAction`/`postDispatchAction`
(REST, not the websocket), **resolve the id yourself inside `execute()`** — see
`_resolve_room()` in `definitions/locations.py:92-100` for the established pattern
(`ObjectDB.objects.filter(pk=kwargs.get("foo")).first()` when the value is an int,
falling through unchanged when it's already an ObjectDB, so the same `execute()`
works for both a telnet `.run()` call passing a resolved object and a REST dispatch
passing a raw id). Declaring `objectdb_target_kwargs` resolves no raw id on that path (it only
checks the id and resolves `<name>_persona_id`, see above), so don't rely on it, and
write at least one test that calls `.run()` with a plain int in that kwarg (not a
mock, not a pre-resolved object) to prove the REST shape actually works.

## Enhancement System

### ActionEnhancement Model
Database entities (techniques, distinctions, conditions) modify base actions via
`ActionEnhancement` records. Each record links a source model (via explicit nullable FKs
with a type discriminator) to a base action key, with a voluntary/involuntary flag.
The `apply()` method dispatches all attached effect configs to their handlers.

### Effect Config Models (effect_configs.py)
Each effect type is a concrete Django model inheriting from `BaseEffectConfig`.
No JSONField — all parameters are proper typed columns with FK integrity.

- **`ModifyKwargsConfig`**: Apply a named transform (uppercase/lowercase) to an action kwarg
- **`AddModifierConfig`**: Set a key-value modifier in `context.modifiers`
- **`ConditionOnCheckConfig`**: Apply a condition gated by a check roll (immunity → difficulty → roll → apply/immunity)

All configs share `enhancement` FK and `execution_order` from the abstract base.

### Effect Handlers (effects/)
- **`registry.py`**: `apply_effects()` queries all config tables, merges by `execution_order`, dispatches to handlers
- **`kwargs.py`**: `handle_modify_kwargs()` — applies named transforms to kwarg values
- **`modifiers.py`**: `handle_add_modifier()` — sets context.modifiers entries
- **`conditions.py`**: `handle_condition_on_check()` — orchestrates immunity/check/apply flow
- **`base.py`**: Shared steps (`check_immunity`, `resolve_target_difficulty`, `apply_immunity_on_fail`)

### Adding a New Effect Type

1. Create a new concrete model in `effect_configs.py` inheriting from `BaseEffectConfig`
2. Import it in `models.py` for Django model discovery
3. Create a handler function in `effects/<name>.py`
4. Register the handler in `effects/registry.py` `_HANDLER_REGISTRY`
5. Add the related name to `_CONFIG_RELATED_NAMES`
6. Write tests in `tests/test_effects.py`
7. Run `arx manage makemigrations actions`

### ActionContext
A mutable execution context built by `Action.run()` and passed to the action's `execute()`.
Contains:
- `action`, `actor`, `target`, `kwargs`, `scene_data` — read context
- `modifiers` — unstructured dict for enhancement-added modifiers
- `post_effects` — callables run after execution
- `result` — set after execution completes

`context.kwargs` is also threaded into `check_availability()` as
`context={"kwargs": context.kwargs, "scene_data": sdm}` so prerequisites can read
action-specific kwargs (see "Prerequisites" above).

### Source Contract
Source models implement one method:
- `should_apply_enhancement(actor, enhancement) -> bool` — involuntary filtering

Sources only answer "does this actor have me right now?" The *effect* of the enhancement
lives on the config model rows attached to the `ActionEnhancement`, not on the source.

### Enhancement Flow in `run()`
1. Build `ActionContext` with SceneDataManager
2. Apply voluntary enhancements via `enh.apply(context)` → dispatches to handlers
3. Query and apply involuntary enhancements via `enh.apply(context)`
4. **Emit `EventName.ACTION_INTENT`** (#3418; skipped when `actor is None`) — fires
   BEFORE the prerequisite gate, since intent means "the actor wants to do this,"
   not "the actor can." A trigger that cancels the flow (`stack.was_cancelled()`)
   short-circuits `run()` with a failure `ActionResult` right here, using the
   flow's `cancel_message` or a generic fallback — no prerequisite check, no AP
   charge, no `execute()`. A `MODIFY_PAYLOAD` step on the `target` field writes
   `context.kwargs["target"]` straight from the step's JSON `value` — correct
   only for a pk-shaped kwarg the action itself resolves (the
   `objectdb_target_kwargs` REST-dispatch shape, see above). Redirecting
   `target` to a real `ObjectDB` instance (so a real `execute()` body can call
   `target.location` etc.) goes through the resolving service function
   instead — `redirect_action_target`
   (`flows/service_functions/actions.py`), the action-layer counterpart of
   the movement-redirect pattern's `redirect_move` (ADR-0242/0243).
5. **Enforce prerequisites** — `check_availability()` is called against the
   post-enhancement (and post-redirect) kwargs; if any prerequisite is unmet, `run()`
   returns a failure `ActionResult` immediately (never reaches `execute()`). This is
   a hard gate, not advisory. See "Prerequisites" below for the kwargs-via-context
   convention.
6. Charge declarative AP + fatigue costs (`_charge_costs`) — fails if AP cannot be
   afforded.
7. Call `execute()` with context and kwargs
8. Run post-effects
9. **Emit `EventName.ACTION_RESULT`** (`_emit_result`, #3418; skipped when `actor is
   None`) — fires for every concluded attempt that reached this point, success or
   failure alike (a prerequisite-gate or AP-cost failure still emits; only the
   intent-cancel path in step 4 returns before any result event). `message` is
   coerced to `""` so authored comparison filters (e.g. `contains`) never receive
   `None`. Gathered at the actor's location **after** `execute()` and post-effects
   run — a successful `traverse` fires `ACTION_RESULT` in the destination room,
   not the room the actor departed from.

Generic per-action event declarations (`intent_event`/`result_event` fields on
`Action`) were removed in #3418 — every `Action` now goes through this same
`ACTION_INTENT`/`ACTION_RESULT` pair; author triggers filtered on `action_key`
(see `flows/events/payloads.py`'s `ActionIntentPayload`/`ActionResultPayload`)
instead of a per-action event name.

## Social Template Actions Return an Honest `ActionResult`

A web dispatch of one drops the `PendingActionResolution` from the reply
(`result_extraction.extract_dispatch_message_data`; it is not JSON), and a `target_persona_id`
that reaches nobody here is refused by `_SocialTemplateAction.web_refusal` (#5403).

`_SocialTemplateAction.execute()` (and subclasses like `EntranceAction`, in
`definitions/social.py`) return a plain `ActionResult` (success/message/data)
built by `_result_from_resolution`, **not** the richer `PendingActionResolution`
some code expects. The resolution object is stashed at
`result.data["resolution"]` — code that does
`result.main_result.check_result.success_level` after e.g. `PersuadeAction().run(...)`
raises `AttributeError: 'ActionResult' object has no attribute 'main_result'`.
Unwrap first: `resolution = result.data["resolution"]`, then
`resolution.main_result...`. (`main_result is None` means a paused resolution
that hasn't rolled its main step yet, which the success rule treats as not
having succeeded.)

**Side-effect wiring:** the shared `_resolve_template` helper (which already
runs `dispatch_effects`) is the right place for any post-resolution side effect
that should apply to *every* social template action
(Persuade/Intimidate/Deceive/Flirt/Perform/Entrance/RestoreSense). Wiring a
side effect into one `execute()` override only covers that one action — the
base `execute()` bypasses it.

## What's Not Built Yet

### SyntheticAction Model
Wholly new actions granted by database entities. Uses parameterized templates
or flow definitions for execution. Same source contract as enhancements.

### CharacterCapabilities Facade
Unified query interface for checking character capabilities. Used by
prerequisites to evaluate "can this character do X right now?" The offscreen-act
gate (#3412, ADR-0246) is a deliberate seed of this future facade, not the
facade itself — building the full generalized interface now was rejected as
premature generalization for a slice that only needed the lifecycle-state
question.

### On-Demand Action Availability
Built (#4030), as a REST read rather than a websocket message: the persona menu
endpoint (`GET /api/actions/characters/<id>/personas/<persona_id>/menu/`, see
"Persona Menu" above) evaluates each action's prerequisites on demand for one
actor/persona pair, not pre-computed for every entity. A per-target endpoint for
items, room objects and exits is the natural next slice, not yet built.
