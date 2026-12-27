# Commands — Reference

Per-command descriptions moved out of `CLAUDE.md` (#5486). Nothing here is loaded automatically;
read it when working on a specific command. The traps that apply to every command stay in `CLAUDE.md`.

### Command Files
- **`evennia_overrides/perception.py`**: `CmdLook` (`feed_kind = "look"`; its own
  `_execute` routes through `send_result`, #3856), `CmdInventory`. The look grammars
  (`look <name>'s <thing>`, `look <thing> on <name>`, `look <thing> in <bag>`, a thing whose
  own name carries `'s` or ` in `, a hidden bearer reading as absent) are typed through the
  handler in `integration_tests/test_handling_your_things_journeys.py` (`LookingAtThings`),
  and `home`/`home/set`/`recall` in `test_coming_home_journeys.py` (#3657 tranche 9); the
  hand-built `tests/test_dispatchers.py`, which built every parser by hand, is gone. A new
  look or movement grammar gets its lines there. A plain look resolves its target through
  the shared input lookup (tranche 9: the loud search had said "Could not find" and the raised
  error said it again, the double line tranche 8 took off every other verb); the drilled
  forms keep their quiet searches and fall through to the plain look, and `_execute`
  rewrites a concealed target's failure in the same words, so an absent name and a hidden
  one still read alike.
- **`evennia_overrides/system.py`**: `CmdNoMatch` (#3856) — the `CMD_NOMATCH` system
  command in `CharacterCmdSet`. Evennia's own no-match reply is an untyped `text`
  frame the web client could not place, so it was silent there; this reproduces
  Evennia's wording (near-miss suggestions via `string_suggestions`, double-quoted,
  joined with "or") and sends it typed `error`. Telnet output is byte-identical. Also
- **`evennia_overrides/moderation.py`**: `CmdBan`, `CmdUnban` and `CmdBoot` (#5679). `ban`
  is our own `func`: it splits the line at its first colon, takes an address only with `/ip`, asks
  first when no account has the name, and ends the sessions the ban covers. `unban` takes one ban off
  the list as it is when staff answer its question. `boot` is our own `func`: it ends each
  session through `ServerSessionHandler.end_session` so that the web client stays out. The whole
  picture is in `docs/systems/registration.md`, "Bans and boot".
- **`CmdOOC`** (`ooc <message>`, `evennia_overrides/communication.py`, #4337): out-of-character
  speech to the room through `OOCSayAction` (key `ooc`): `<OOC> Name says: text`, typed `ooc`
  for the web feed, sent to the `say` audience (the broadcast-exclusion seam) minus anyone who
  has OOC-muted the face the speaker is wearing (`mute_services.ooc_muter_account_ids`; an
  account-level mute does not follow the player to another face here, because the room
  would see the gap and link the faces, ADR-0204), named per listener so a mask shows the
  mask, never written to the scene log. It replaced Evennia's `ooc` (alias `unpuppet`), which
  `AccountCmdSet` now removes: that one unpuppeted into the stock account screen, and nobody
  steps out of character on purpose any more (login always puppets, ADR-0294). A session can
  still be left with no character (a retirement, a refused puppet, several characters and none
  chosen), and there Evennia's account `look` (`CmdOOCLook`) still draws the stock screen.
  `ooc` is in `DEAD_ALLOWED_ACTION_KEYS`, since the player talking is never the character
  acting. `@ic` stays as the telnet way to switch characters.
- **`evennia_overrides/communication.py`**: `CmdSay`, `CmdWhisper`, `CmdPose`, `CmdPage`,
  `CmdPemit` (`pemit <name>[,<name>...]=<text>`, `cmd:all()`, #906/#2117 — private GM narration to
  specific characters via `PemitAction`, gated on `MinimumGMLevelPrerequisite(GMLevel.STARTING)`,
  staff bypass preserved), `CmdEmit` (`emit <text>`, `cmd:all()`, room-wide narration with no
  name prefix via `EmitAction`; a bare emit carries no GM-level gate). Both commands' own
  `get_prerequisites()` add `NarratesOwnPromptPrerequisite` (#4101), which no-ops unless a
  `prompt` kwarg is present, so the `prompt=<id>` option below is the only path that
  gates on the prompt's own addressed-GM-or-staff rule (`narration_prompt_for`). Both commands
  gain that option:
  `emit prompt=<id> <text>` / `pemit prompt=<id> <name>[,<name>...]=<text>` pass `prompt=<id>`
  through to the action, linking the delivered line back to that GM prompt
  (`world.gm.prompt_services.link_prompt_narration`); the web composer's send buttons dispatch
  the same two actions with the same kwarg. `CmdSay` gains a per-utterance language switch (#2993): a leading
  `say (tongue) text` tag (`_LANGUAGE_TAG_RE`, iexact `Language` name lookup) sets `language_id`
  for that one say only, without touching the speaker's sticky `current_language` — an unknown
  tongue raises `CommandError` naming it; no tag leaves kwargs unchanged (the sticky/current path).
  `CmdWhisper` and `CmdMutter` echo the speaker their own line (`You whisper to Hobb, "..."`,
  `You mutter to Hobb, "..."`), tagged `interaction_echo` so the web client drops the frame
  as it does a pose's (#3657: telnet had answered both with nothing); `CmdPemit` echoes the
  narrator the same way (`You narrate to Ysmay, Hobb: ...`). `CmdPage` takes its
  `integration_tests/test_faces_silences_and_the_floor_journeys.py`; `tests/test_cmd_page.py`
  keeps only the web form descriptor.
- **`language.py`**: `CmdSpeak` (`speak [<language>]`, #2993) and `CmdTrainLanguage`
  (`train language <language> [=<teacher>]`) read their lines through forms (#5350):
  `SetLanguageAction` sets (or, with no argument, resets to the universal default) the
  caller's sticky `current_language`, and `TrainLanguageAction` takes the optional
  `=<teacher>` as a person in the room, checked for FLUENT-teacher rates (silent self-study
  fallback otherwise, as `CmdTrain` does). A language is found by name (any case, or the start
  of one) and a teacher not here is the shared "'<typed>' not found."
- **`evennia_overrides/movement.py`**: `CmdGet`, `CmdDrop`, `CmdGive` (#1909: swaps to
  `GiveCoinsAction` when the item-name text parses as money via `parse_coppers`),
  `CmdHome` (bare `home` recalls; `home/set` delegates to `SetPrimaryHomeAction` (#2036) —
  the same seam `room/home` and the web "Set as Home" button use, replacing a hand-rolled
  owner/tenant check that never accepted org-derived standing or wrote
  `CharacterSheet.current_residence`)
- **`evennia_overrides/items.py`**: `CmdWear`, `CmdUndress`, `CmdRemove`, `CmdPut`,
  `CmdWithdraw` (`withdraw <item> from <container>`; also the `withdraw coins <amount>`
  loose-cash branch, #1909 — the `withdraw` command key was already spoken for by
  `TakeOutAction`, so the coin path rides a `coins` prefix on the same command rather
  than a colliding new one), `CmdUse`. Every player path of these, of `get`/`drop`/`give`
  and of `grant_item` is typed through the handler in
  `integration_tests/test_handling_your_things_journeys.py` (#3657 tranche 8; the hand-built
  `tests/test_use_command.py` is gone); a new item verb gets its lines there.
- **`currency.py`**: `CmdDeposit` (`deposit <item>`), `CmdSteal` (`steal <item>` /
  `steal <item> from <container>`, mirrors `CmdGet`'s two grammars but always
  dispatches `StealAction` — no plain-take fallback), `CmdSecure`
  (`secure <container>=<open|friends|owner_only>`) — the #1909 physical-currency
  interplay commands.
- **`evennia_overrides/exit_command.py`**: `CmdExit` (dynamic exit traversal)
- **`crafting.py`**: `CmdCraft` (`craft`, #1866, gem cut added #3006 Task 3) — the
  telnet face of facet/style/gem crafting. One `ArxCommand` reads `craft facet
  <facet> on <item>`, `craft removefacet <facet>`, `craft style <style> on
  <item>`, `craft quote [facet=<facet>] [style=<style>] item=<item>`, `craft create
  <template> [name=<name>] [description=<text>] [for=<person>] [from=<source>]` and
  `craft cut <item>`, calling `AttachFacetAction`/`DetachFacetAction`/`AttachStyleAction`/
  `CutGemAction` directly (`actions/definitions/crafting.py`) — the same seam
  `ItemFacetViewSet`/`ItemStyleCraftViewSet`/`GemCutViewSet` now dispatch through.
  No business logic in the command. Every subverb is typed at a real bench (the
  Enchanting recipes authored, a lab station in the room, the roll forced each way) in
  `integration_tests/test_working_the_town_journeys.py` (`CraftingAtTheBench`, #3657
  tranche 14; the hand-built `tests/test_crafting.py`, which mocked every action, is
  gone). The attach, create and detach actions now answer in words ("You work Glow into
  plain sword (Common quality).", "The work fails; Glow does not take.", "You craft Fang
  (Common quality).", "You strip Glow from plain sword."): they had returned data alone,
  so telnet said nothing either way. A failed `craft create` still makes the item, at
  the floor tier (#2886).
- **`investigation.py`**: `CmdSearch` (`search`, alias `investigate`, #1866) — a bare
  telnet delegate to the pre-existing `SearchAction` (`actions/definitions/
  investigation.py`), which had zero telnet command before. Mirrors `CmdRest`'s
  (`fatigue.py`) thin-shell shape. #1825 adds the `search start [<lead>]` subverb —
  `ListResearchLeadsAction` lists your held RESEARCH-mode leads, and
  `StartInvestigationAction` takes one by number or name (opens the collaborative
  investigation project at an active LAB; #5350). The Search check rolled
  against a placed clue's difficulty, the lead held, the list and the investigation
  opened at a real Lab are typed in
  `integration_tests/test_minding_your_own_affairs_journeys.py` (`SearchingTheRoom`,
  #3657 tranche 18; the hand-built `tests/test_investigation.py`, which mocked the
  action, is gone).
- **`outfit.py`**: `CmdOutfit` (`outfit`, #1866) — the outfit CRUD + wear/present
  namespace. One `ArxCommand` routes a leading subverb (`save`/`rename`/`delete`/
  `addslot`/`removeslot`/`wear`/`undress`/`present`) to `SaveOutfitAction`/
  `RenameOutfitAction`/`DeleteOutfitAction`/`AddOutfitSlotAction`/
  `RemoveOutfitSlotAction` (`actions/definitions/outfits.py`) plus the pre-existing
  `ApplyOutfitAction`/`UndressAction`/`PresentOutfitAction` — the same Actions
  `OutfitViewSet`/`OutfitSlotViewSet` now dispatch through. Bare `outfit`/
  `outfit list` shows a status hub. The lines are `outfit save <wardrobe> as <name>`,
  `outfit rename <outfit>=<name>`, `outfit delete <outfit>`, `outfit addslot <item> to
  <outfit> region=<region> layer=<layer>`, `outfit removeslot <outfit> region=<region>
  layer=<layer>`, `outfit wear <outfit>`, `outfit undress` and `outfit present <outfit> at
  <event>`. Every subverb, the hub and the usages are
  typed through the handler in `integration_tests/test_handling_your_things_journeys.py`
  (`KeepingAWardrobe`); the hand-built `tests/test_outfit.py`, which mocked every action's
  `run`, is gone.
- **`places.py`**: `CmdPlaces` (`places`, #1866) — join/leave a Place (named
  sub-location) in the caller's current room. Bare `places` lists active Places
  there; `places join <name>` resolves a Place by name scoped to the caller's room
  (telnet has no pk to reference); `places leave` leaves whichever Place the
  caller's active persona currently occupies. Calls `JoinPlaceAction`/
  `LeavePlaceAction` (`actions/definitions/places.py`) directly.
- **`tavern_games.py`**: `CmdGame` (`wager`, #3292) - coin-stakes dice gambling at the
  caller's current Place. Bare `wager` shows the open table there, if any; `wager open
  <name>=<ante>` opens one; `wager join`/`wager roll`/`wager leave` act on the single
  open session at that Place. Every subverb dispatches the matching REGISTRY action
  (`tavern_game_open`/`_join`/`_roll`/`_leave`, `actions/definitions/tavern_games.py`)
  -- the same seam the web Place-bar game widget uses. A whole hand, the refund, the
  room's rows, the weekly cap and every refusal are typed at a real Place with real
  purses in `integration_tests/test_working_the_town_journeys.py` (`PlayingAtTheTable`,
  #3657 tranche 14; the hand-built `tests/test_tavern_games.py` is gone). Bare `wager`
  now reads the table inside the command's error handling (away from any Place it had
  raised past the handler), and an ante the purse cannot cover is the service's own
  `CannotCoverAnteError` ("You don't have the coppers to cover the ante.") rather than
  the ledger's `ValidationError` escaping the command.
- **`positions.py`**: `CmdPosition` (`position`, #2005/#3385) — the telnet face of the tactical
  position graph, mirroring `CmdPlaces`' shape. Bare `position` lists the caller's current
  room's staged positions with kind, occupants, and ADJACENT-reach adjacency (or
  `"This room has no positions staged."`); `position <name>` resolves a `Position` by name
  scoped to the caller's room (case-insensitive exact, then unique-prefix) and dispatches
  `TakePositionAction` when the caller is unplaced, else `MoveToPositionAction`
  (`actions/definitions/positioning.py`) — the same seam the web position panel uses.
  Ineligible/gated/non-adjacent failures surface the action's own error text verbatim.
  `position fly`, `position land`, `position pass <position>` and `position stunt <feature> to
  <position>` take flight, come down, force past a held place and use a feature to reach one.
  `position place <target>=<position name>` (#3385, also typed `position/place`) dispatches `GMPlaceInPositionAction` —
  `<target>` resolves via a co-located `self.caller.search(...)`, `<position name>` via the
  shared `resolve_position_by_name` helper (`commands/utils/gm_resolution.py`); no gate in
  the command, the Action re-checks `_actor_may_gm_place` server-side. Lives here rather than
  `CmdEncounter` because the gate is "staff, or the active *scene's* GM" — nothing to do with
  a live `CombatEncounter` existing, unlike every `CmdEncounter` subverb.
- **`windows.py`**: `CmdOpenWindow`/`CmdCloseWindow` (`window open <exit>`/`window close <exit>`, #2175) —
  thin `ArxCommand`s over `OpenWindowAction`/`CloseWindowAction`
  (`actions/definitions/windows.py`), the door-lock shape: the exit resolves through
  the shared input lookup in the caller's room ("Could not find an exit called '<name>'."), the
  action refuses a non-window exit and the owner-or-tenant standing lives in
  `IsExitRoomOwnerPrerequisite`. Evennia's builder `@open` keeps its `@`, so the keys do not
  collide. Both verbs, the usages, a door, a guest refused and the web's dispatch are typed
  in `integration_tests/test_minding_your_own_affairs_journeys.py` (`OpeningAWindow`, #3657
  tranche 18; the hand-built `tests/test_windows.py`, which mocked both actions, is gone).
- **`deeds.py`**: `CmdDeed` (`deed`, #1503) — `deed spread <deed name or id> [effort=<low |
  medium | high>] [specialization=<name or id>] [pose=<text>]` and `deed story <deed name or
  id>=<written account>`, a `DispatchCommand` over the two SCENE_ADAPTIVE actions
  `spread_tale` and `save_deed_story` (`actions/definitions/deeds.py`). The deed resolves
  among `get_spreadable_deeds(persona)` (society awareness, own deeds, deeds heard told); a
  spread needs the room's active scene with the caller a participant, and the scene's
  anti-spam cooldown applies to the next spread or story. Its usage is sent, not raised
  (#3657 tranche 18: a bare `deed` reached the player as "there was an error"). The tale
  told on a real Spread a Tale roll, the listener's knowledge and story, and every refusal
  are typed in `integration_tests/test_minding_your_own_affairs_journeys.py`
  (`SpreadingATale`; the hand-built `tests/test_deed_commands.py`, which mocked the
  dispatch, is gone).
- **`door.py`**: `CmdLock`/`CmdUnlock` (`lock`/`unlock`, #1866) — real
  implementation (replacing the former stubs) dispatching to `LockAction`/
  `UnlockAction` (`actions/definitions/doors.py`). Room-owner/tenant gated via the
  Actions' prerequisite, not in the command; no key-item system — lock state is
  `ExitProfile.is_locked` (and `lock_level`), checked by
  `ExitState.can_traverse`. `CmdPick`/`CmdBreak` (`door pick`/`door break`, #2176) —
  the intruder path: `door pick` dispatches `PickLockAction` (key `"pick_lock"`,
  check-gated Wits + Larceny, concealed deed); `door break` dispatches
  `BreakExitAction` (key `"break_exit"`, always succeeds, damages building
  condition tier by 1, non-concealed deed). Both gated only on
  `HasCharacterSheetPrerequisite` — no owner/tenant standing required. All four are
  typed through the handler at a real gate in
  `integration_tests/test_keeping_a_house_journeys.py` (`LockingTheDoor`, #3657 tranche
  13: a guest kept out and let through, the Lockpicking check rolled for real, the room
  lines and the deeds); the hand-built `tests/test_door.py`, which mocked every action's
  `run`, is gone.
  `CmdKnock` (`knock <exit>`), `CmdVisit` (`visit`, `visit <name>`) and
  `CmdAllowForcing`/`CmdForbidForcing` (`door allow`/`door forbid`) are the apartment acts
  (#5819, `docs/systems/apartments.md`); `sheet/homes` is in `commands/account/sheet_sections.py`.
- **`offer_registry.py`**: `OfferHandler` protocol, `_REGISTRY`, `register_offer_handler`,
  `get_all_pending`, `find_handler` — pure-Python in-process registry; no DB model.
- **`consent.py` answers offers**: `decline` and its alias `deny` are `CmdDecline`, beside `CmdAccept`;
  both answer a registry offer first, else a consent request.
- **`scene.py`**: `CmdScene` (`scene`) — the scene-lifecycle namespace, thin over the Actions in
  `actions/definitions/scenes.py`: `scene start [name]` (`StartSceneAction`, which keeps the
  typed name (#3657: it was parsed and dropped, so every scene was "Scene at <room>") and also
  enrolls any present table-owning GM via `enroll_present_table_gms`, #2113), `scene finish`
  (`FinishSceneAction`), `scene gm <name>` (`GrantSceneGMAction`, #2113 — the fallback GM grant
  for cases auto-enrollment can't reach: gated on `actor_can_administer_scene` + the target
  holding a `GMProfile`), `scene round [...]` (`SetRoundModeAction`, `actions/definitions/
  rounds.py`), `scene succor <ally>` / `scene interpose <ally>` (`SuccorSceneAction`/
  `InterposeSceneAction`, #1744/#1316), bare `scene`/`scene status` (read-only round status, no
  action). Web reaches `StartSceneAction`/`FinishSceneAction`/`GrantSceneGMAction` through the
  same generic available-actions dispatcher. See "Scene Administration" in
  `docs/systems/scenes.md`. No business logic in the command. Every subcommand is typed
  through the handler in `integration_tests/test_playing_a_scene_journeys.py` (`RunningAScene`,
  `PacingTheRoom`); the hand-built `test_scene_command` and `test_scene_round_journey_e2e`
  are gone (#3657 tranche 5, ledger `docs/testing/ledger/commands.csv`), as are the
  hand-built tests for `react`, `places`, `event`, `persona` and the block/mute commands,
  whose lines live in the scene, faces and gathering journeys.
- **`scene_checks.py`**: `CmdCheck` (`check`, #3295) and `CmdCallCheck` (`check call`), thin over
  the five Actions in `actions/definitions/scene_checks.py`. `check` / `check find <term>`
  browse the catalog (a read, no Action); `check <name> [at <band>]` rolls `SceneSelfCheckAction`
  and the narration reaches the room; `check answer <id>` / `check decline <id>` answer a GM's
  call; `check propose <name>=<intent>` sends a proposal to staff. `check call
  <name>=<a>,<b> [at <band>]` (Junior GM or higher, `MinimumGMLevelPrerequisite`) runs
  `CallForCheckAction`, which tells each target the call and the two lines to type
  (#3657: the web feed got the call and the narration carried no id, so a telnet target was
  never prompted) and echoes the narration to telnet bystanders on commit. No business logic
  in the command.
- **`encounter.py`**: `CmdEncounter` (`encounter`, #1494, create #3388, #5350) — the GM
  combat-encounter lifecycle namespace, read through forms. Each sub-verb is a form that reaches
  an action in `actions/definitions/gm_combat.py` (the inputs that need a shape are in
  `actions/definitions/encounter_inputs.py`; the web sends the same rows by number under the
  usual `<name>_id` key). Grammar: `encounter create|start <timed|ready|manual>`,
  `begin`, `resolve`, `pause`, `end`, `default <tier>`, `addpc <character>`, `removepc
  <participant>`, `removenpc <opponent>` (#3382), `spawn <template> [at <position>]` (#3424),
  `stakes <level>`, `risk <level>`, `pace <mode>`, `timer <minutes>`, `curve <name|none>`
  (#3383, #3552; each is a thin action over `UpdateEncounterSettingsAction`:
  `set_encounter_stakes`, `set_encounter_risk`, `set_encounter_pace`, `set_encounter_timer`,
  `set_encounter_curve`), and the three that carry options, typed before the name:
  `encounter add [tier=<tier>] [pool=<number>] [level=<number>] [<position>=]<name>` (#3385,
  #5405), `encounter addnamed [tier=<tier>] [pool=<number>] <named NPC>` (#4373) and
  `encounter duel [tier=<tier>] [pool=<number>] <character>=<opponent>` (#3068). A name may hold
  spaces; a pool is a number; a position is found by its exact name in the room. `create` is
  gated by `can_create_encounter_for_scene` (staff, scene GM or co-owner), broader than every
  other sub-verb, which `_actor_may_gm_encounter` gates (staff or `encounter.scene.is_gm`);
  `duel` is gated on the scene's GM, owner or staff and only proposes a lethal duel, which opens
  once the targeted player accepts with `duel accept`. An opponent, a fighter or a character is
  found only for the one who runs the fight: anyone else is told `'<typed>' not found.`, so a
  typed name tells them nothing about who is in it. Typed in
  `integration_tests/test_running_an_encounter_journeys.py`.
- **`consent.py`**: `CmdIntimidate`, `CmdTaunt` (`taunt <name> [aim=<what for>]`; while the caller or the target is in a fight it dispatches the `taunt` action, which declares the round's taunt, #5328), `CmdPersuade`, `CmdDeceive`, `CmdFlirt`, `CmdSeduce`, `CmdPerform`, `CmdEntrance` (`enthrall`), `CmdRestoreSense` — telnet shells for social consent-flow actions (#1337/#1338/#1695). `CmdRestoreSense` is typed `calm <character>` (#5381: the action reads Calm; its registry key stays `restore_sense`, which is not a typed word). Every one takes `aim=<what for>` (#5381), the tail of the sentence the target reads on their prompt (`seduce Aldric aim=into leaving with her`). Its text runs to the next clause word (`pull=`, `burn=`) or the end of the line, and `feed`/`drain` also take the mode as `<character>=<mode>`. The answer is in the action's own phrase, "You try to calm Hobb down. Awaiting their response (request #N)." (`world.scenes.pending_actions.own_attempt_line`), and "Whom do you want to calm?" names the typed word. An NPC nobody plays has answered already, so the actor reads the result instead (#5777). A telnet request is sent with no pose, so the room reads nothing until its result; the target reads one line with the words to type (`world.scenes.request_prompts`). `CmdAccept` (extended to check offer registry first; consent
  fall-through unchanged), `CmdDecline` (`decline`, alias `deny`) — target responses. All call `create_action_request` / `respond_to_action_request` — the same service the web viewset calls.
  Every player path (the verb in and out of a scene, no target, an absent name, `accept`,
  `deny`, `accept/<band> <id>`, `deny/blacklist`, nothing pending) is typed through the
  handler in `integration_tests/test_faces_silences_and_the_floor_journeys.py`
  (`PressingSomeoneInAScene`, #3657 tranche 9); `tests/test_consent_commands.py` keeps only
  the action-key registry map and the pull-token parsing. One gap is open on #3657: the telnet
  target is never told a request opened (the actor alone sees the request number). The other
  gap, that `create_action_request` consulted no consent rule so a telnet `intimidate <name>`
  still opened the request, is fixed by #5412: a closed action reads `<name> is not receptive.`
  and writes nothing (`journeys.md`, "Consent settings bind social actions").
- **`social/friends.py`**: `CmdFriend` (`friend <name>`, `friend/all <name>`), `CmdUnfriend`,
  `CmdFriends` — the OOC friends list, per character or across every character of the
  account; a character who has blocked the caller is "not available" with the block never
  named. Typed through the handler in the faces journey (`KeepingAFriendsList`, #3657
  tranche 9; the hand-built `tests/test_friends_commands.py` is gone).
- **`allegiance.py`**: After-fight allegiance choices for a charmed, turned, or calmed NPC
  (#4091, ADR-4091). `CmdSettle` (`sway settle <character>`) dispatches the
  one `settles_allegiance` `ActionTemplate` through the ordinary scene social-action pipeline
  (action key `settle`) - anyone present may settle the hold, not just the one who applied it.
  `CmdSendAway` (`sway dismiss <character>`) dispatches `SendAwayAction` (key `send_away`,
  `actions/definitions/allegiance.py`): resolves a named target to its `target_persona_id`, or
  (for a nameless ephemeral opponent with no persona) its live `WON_OVER` `combat_opponent_id`.
  `CmdRetain` (`sway retain <character>=<informant|contact|personal_favor>`) dispatches
  `CharmAssetAction` (key `charm_asset`, `actions/definitions/charm_asset.py`, #2502) - taking a
  charmed named NPC into service as an `NPCAsset`; the hyphenated and underscored spellings of
  `personal_favor`/`personal-favor` both resolve. Both `sway dismiss` and `sway retain` are gated by the
  same `world.npc_services.allegiance.actor_holds_sway_present` predicate the persona menu's
  "Send away"/"Take into service" items and the won-over digest row's flags also consult.
- **`social/grievance.py`**: `CmdGrievance` (`+grievance`, #1429) — the telnet face of the secret-victim grievance prompt; thin over `world.secrets.services.register_secret_grievance` (the same service the web `/api/secrets/grievance/` endpoint calls). A wronged character picks a `GrievanceOption` for a secret they've learned; it applies a one-sided relationship swing toward the perpetrator. The menu, an answer by name and by number with the conflict gauge read, and every refusal are typed in `integration_tests/test_granting_and_staging_journeys.py` (`AnsweringAWrong`, #3657 tranche 15; the hand-built `tests/test_grievance_command.py` is gone).
- **`ceremonies.py`**: `CmdCeremony` (`ceremony`, #2289) — the rite family, thin over the Actions
  in `actions/definitions/ceremonies.py`: `ceremony/<funeral|blessing|sermon|wedding|coronation|
  conversion|rite> [<name>,...][=<being or title>]` opens one (`OpenCeremonyAction`; the space
  form `ceremony funeral Hobb` works too), `ceremony/offering <item>[,...]`, `/speech
  <name>[=<honoree>]`, `/finish` and `/abandon` direct it (the officiant's, abandon also
  staff's), bare `ceremony` shows the rite underway here. `conversion` joined the open
  subverbs in #3657 tranche 16: the action always took the type, but telnet could not open
  the rite that mints the convert's `WorshipConversionOffer`; `seance` stays TehomCD's. The
  hub and the refusals name a character by key and a persona by `.name` (they had read
  "Sheet for Hobb" and "Ysmay (Primary)"), and the usage line keeps spaces around its
  separators (a bare `|b`, `|s` or `|r` is a colour code). A blessing, a funeral, a sermon
  and a tier 3 rite, the offering, the speech, the finish and the abandon are typed in
  `integration_tests/test_keeping_the_faith_journeys.py` (`ConductingACeremony`; the
  hand-built `tests/test_ceremony_command.py`, whose caller was a `MagicMock`, is gone).
  Wedding and coronation keep their world-level tests (`world/ceremonies/tests`).
- **`conversion.py`**: `CmdConversion` (`accept conversion`/`decline conversion`, #2361) — the convert's inbox: bare
  `accept conversion` lists PENDING offers whose rite is still open
  (`pending_conversion_offers_for_account`, the web inbox's own read; tranche 16: it had
  listed a closed rite's offer, whose answer was then refused), `accept conversion <id>`/`decline conversion
  <id>` answers through `RespondConversionOfferAction` (telnet accepts sincerely; the
  lip-service choice is the web dialog's). Typed in `AnsweringAConversion`, with the rite
  opened by `ceremony/conversion` and concluded by `ceremony/finish`, the convert's worship
  read back (the hand-built `tests/test_conversion_command.py` is gone).
- **`worship.py`**: `CmdPray` (`pray [ap=<n>] <being>=<words>` and `pray [ap=<n>] for <character> to
  <being>=<words>`, `PrayAction`: AP spent praying at a holy site earns favor up to a weekly
  limit; in dire straits it is one graded roll, for oneself or, with `for`, for a character
  present, #4349), `CmdVision` (`vision[/reveal] [prayer=<id>] <character> from <being>=<prose>`,
  `cmd:perm(Admin)`, `SendVisionAction` spending the being's pool
  and delivering the prose as a VISIONS narrative message), `CmdInvoke`, `CmdPledge` and
  `CmdSacrifice` (#3779, #4333), all on forms (#5350): `invoke [<being>]` is `InvocationOptionsAction`, bare `pledge` is `OwnPledgeAction`, `pledge <being>` is `PledgeOffersAction`, `pledge <pledge> to <being>[=<prayer>]` is `TakePledgeAction`, `pledge/close[=<item>,...]` is `ClosePledgeAction` and `sacrifice <item>,...[=<being>] [line=<words>]` is `SacrificeAction`. `pray` and `vision` are typed in `PrayingAndTheVision` and `CallingOnTheGodsInDanger`
  (#3657 tranche 16; the hand-built `tests/test_worship_commands.py`, which mocked the
  actions, is gone); `pledge` and `sacrifice` in `integration_tests/pipeline/
  test_pledge_telnet_e2e.py` and `test_item_that_fed_resonance_journeys.py`.
- **`sphinx.py`**: `CmdSphinx` (`sphinx <vow>`, #2640) — the Sphinx of Black Quartz's
  read-only verdict over `world.covenants.sphinx.judge_vow`, the same call the REST
  `CovenantRoleViewSet.sphinx` makes. Typed in `AskingTheSphinx` (tranche 16; the
  hand-built `tests/test_sphinx_command.py` is gone; its no-sheet refusal is unreachable
  through the handler for a played character).
- **`ritual.py`**: `CmdRitual` — telnet face of
  `PerformRitualAction` and multi-participant session lifecycle:
  - `ritual <name> [k=v ...]` — single-actor ritual performance (SERVICE rituals execute
    immediately; CEREMONY rituals create a `PendingRitualEffect` for finisher commands).
    The words are `thread=`, `tradition=`, `affinity=`, `resonance=`, `from=` and `amount=`; the Rite of
    Honors takes its own:
    - `ritual Rite of Honors honoree=<name> deed=<id> title=<text> body=<text>` (#3466)
      — amplify a witnessed deed — OR
      `ritual Rite of Honors honoree=<name> event=<id> name=<text> title=<text> body=<text>`
      — establish a new one; exactly one of `deed=`/`event=` must be given (both or
      neither is refused, by name; `name=` without `event=` is refused too).
      The one single-actor ritual with free-text kwargs (a persona name, a title, a
      journal body). `PerformNamedRitualAction`
      (`actions/definitions/ritual.py`) reads these when
      `ritual.service_function_path == HONORS_SERVICE_PATH`
      (`world.societies.honors.HONORS_SERVICE_PATH`). `honoree` resolves to a `Persona`
      by exact (case-insensitive) name, globally — never room-scoped, since honoring is
      unrestricted by presence or life-state (Decision 7: a posthumous honoree may be
      off-scene or dead). Persona names are NOT globally unique
      (`unique_persona_name_per_character` is per-character) — more than one match
      refuses with a disambiguation message rather than silently picking the first
      (#3466 whole-branch-review I3, this repo's no-implicit-first-item-selection
      rule). On the amplify form, the resolved `honoree` is additionally checked
      against the resolved deed's own `persona` — the amplify service call ignores
      `honoree_persona` entirely (it always honors `deed.persona`), so a mismatch is
      refused here rather than silently honoring someone other than who was named.
      `deed` resolves to a `LegendEntry` by pk; `event` resolves to a `LegendEvent` by
      pk. This lives in the action, not in `commands.ritual_adapters` (that registry
      is consulted only on the session draft/join path below) and not inside
      `honor_deed` itself (shared with the REST dispatch path, which passes
      already-resolved model instances — `world/societies/honors.py`).
  - `ritual sessions` — list pending sessions
  - `ritual draft <name> invite=<char>[,<char>] [<extra k=v ...>]`
    — draft a session; extra kwargs are adapter-specific (see `ritual_adapters.py`):
    - soul-tether BILATERAL: `role=sinner|sineater resonance=<name> [channel=<name>]`
      (`channel` names the resonance the Sineater's own thread channels, #5177; blank uses
      the Sineater's strongest resonance of their main affinity)
    - covenant induction: `covenant=<name>` (the covenant to induct into)
    - banner-call rise: `covenant=<name>` (the dormant STANDING covenant to rise)
    - organization induction: `organization=<name>` (the non-Covenant organization to induct into)
  - `ritual join <id> [<extra k=v ...>]` — accept your invitation; adapter-specific join
    kwargs:
    - soul-tether: `role=sinner|sineater`, and `resonance=<name>` for the Sinner's own half
    - covenant induction: `role=<covenant role name>` (inductee picks their role)
    - banner-call: no extra tokens (members simply accept)
    - Durance: `testament=<oration>` (inductee's oration) + `path=<name>` (optional
      Potential path for the level-3 semi-crossing). For site-convened sessions
      (where `DuranceAdapter.should_auto_fire` returns `True`) the session fires
      automatically on `ritual join` — no `ritual fire` is needed.
  - `ritual decline <id>` — decline your invitation
  - `ritual fire <id>` — fire the session (initiator only)
  - `ritual cancel <id>` — cancel a pending session (initiator only)

  `_handle_draft` / `_handle_join` are generic — they call `get_adapter(ritual)` from
  `ritual_adapters.py` to translate flat `key=value` tokens into the typed structures the
  session services expect. Session subcommands call `draft_session` / `accept_session` /
  `decline_session` / `fire_session` / `cancel_session` directly. Drafting from a typed line is the
  module function `draft_ritual_session`, which `tether burden|bear` also calls. `ritual fire` answers a
  `RitualSessionError` or a `SoulTetherError` with its own sentence, and the session stays.
- **`ritual_adapters.py`**: per-ritual draft/join adapter registry, keyed on
  `ritual.service_function_path`. Adapters translate the flat `key=value` tokens that
  `CmdRitual._handle_draft`/`_handle_join` parse into `DraftParse`/`JoinParse` dataclasses
  the session services accept. Five concrete adapters:
  - `SoulTetherAdapter` — `role=` / `resonance=` for the soul-tether BILATERAL
    session.
  - `CovenantInductionAdapter` — `covenant=<name>` on draft (emits a session-level COVENANT
    reference); `role=<covenant role name>` on join (emits a COVENANT_ROLE reference the
    induction service reads).
  - `BannerCallAdapter` — `covenant=<name>` on draft; no join tokens (members simply accept
    the rise).
  - `OrganizationInductionAdapter` — `organization=<name>` on draft (emits a
    session-level ORGANIZATION reference for the generic, non-Covenant org-induction
    ritual, #1868); no join tokens (members simply accept — unlike Covenant Induction,
    there is no rank to choose since `join_organization` assigns the base rank
    automatically).
  - `DuranceAdapter` — Ritual of the Durance (class-level advancement). `parse_join`:
    `testament=<oration>` → `participant_kwargs["testament"]`; `path=<name>` → path pk via
    `resolve_advanced_path_by_name` (for the level-3 POTENTIAL semi-crossing). `should_auto_fire`:
    True when `session.session_kwargs["site_convened"] == "1"` — a marker stamped by
    `convene_durance_at_site` at draft time; False for any session drafted via plain `ritual draft`
    (the officiant fires manually with `ritual fire <id>`). The check is on the session-level marker
    only — NOT on whether the initiator is a `DuranceTrainingSite` trainer-of-record anywhere; that
    older check over-triggered a live witnessed ceremony if the officiant also held a trainer role at
    any site. `parse_draft`: no-op (officiant supplies nothing extra at draft time).
  Unregistered rituals use the base `RitualDraftAdapter` (no-op empty parses — the behavior
  before adapters were introduced). `get_adapter(ritual)` is the public entry point.
- **`weave.py`**: `CmdWeaveThread` (`thread weave`) — telnet face of `WeaveThreadAction`; parses
  `thread weave resonance=<name> <anchor>=<value> [name=<...>]`, one anchor kwarg per call (#2033
  extends the original TRAIT-only reference grammar to mirror `ThreadSerializer
  ._resolve_target`'s `TargetKind` coverage): `trait=<name or id>`,
  `track=<partner>/<type name>` (#3957: the caller's OWN side of the tie
  (`CharacterRelationship`) toward the named partner, which must hold an OPEN label of
  that `RelationshipType`, and whose claimed tier must reach
  `RelationshipGrowthConfig.thread_min_tier` — partner name resolves via
  the shared input lookup, the same found/not-found/numbered-disambiguation convention every
  other command uses),
  `capstone=<id or title>` (one of the caller's OWN recorded `RelationshipCapstone` rows),
  `facet=<name or id>`, `technique=<name or id>` (the thread technique perks attach to; caller must know it),
  `role=<name or id>` (covenant role), `mantle=<name or id>`. SANCTUM (own slot grammar,
  `commands/sanctum.py`) and GIFT (CG/latent-provision only) are not reachable from this
  generic grammar. `weave_thread` (`world/magic/services/threads.py`) asserts ownership on
  the RELATIONSHIP_TRACK/RELATIONSHIP_CAPSTONE anchors (`relationship.source ==
  character_sheet`, raising `RelationshipBondNotOwned`) — protects the web path too, since
  both routes converge on the same service call. Proves the direct-viewset→Action telnet
  pattern (#1337)
- **`alterations.py`**: `CmdMageScar` (`scar`) — telnet face of `ResolveAlterationAction` (#1490); lists (`ListPendingAlterationsAction`) and resolves pending Mage Scars by library template or scratch-authored fields, all on forms (#5350). `scar` / `scar list`, and `scar resolve <pending> [scratch] [template=<library scar>] [name=] [player=] [observer=] [weakness=<damage type>] [weaksize=] [bonus=] [reactivity=] [visible=yes|no] [parent=<scar>] [spot=<body spot>] [entry=] [ownentry=]`. Each `word=` value runs to the next such word, so a description keeps its spaces. The pending scar is found by number or its resonance's name, a library or parent scar by number or name, a damage type by name; a name that finds none is the shared "'<typed>' not found." The web view sends `pending_id`, `library_template_id`, `weakness_damage_type`, `parent_template` and `is_visible_at_rest` as "yes" or "no".
- **`imbue.py`**: `CmdImbue` (`thread imbue`) — finisher for the Rite of Imbuing CEREMONY;
  reads `thread imbue [thread=<name|id>] [resonance=<name>] amount=<n>` through a form (#5350).
  `ImbueAction.inputs` is `thread` (one of the caller's own threads), `amount` (a whole number,
  1 or more) and `resonance` (a held resonance; left out, the thread's leading resonance pays,
  #5123). A resonance she does not hold, or a thread that is not hers, is the shared
  "'<typed>' not found." Requires an active `PendingRitualEffect` for Rite of Imbuing; calls
  `spend_resonance_for_imbuing` to advance thread level.
- **`threads.py`**: `CmdThreads` (`threads`, #1993) — the thread management hub. Bare
  `threads`/`threads list` shows all the caller's active threads (anchor, each resonance with
  its share of the thread in words, display level) via `anchor_label_for` (`world/magic/crossing/handlers.py`, the same
  helper the crossing ceremony uses; a Gift thread reads as its Gift's name). Each line prints
  the name a player can type (`thread_label`, `commands/utils/thread_lookup.py`). That module
  is the one thread lookup (`find_thread`, read by the `OwnThread` shape in `actions/definitions/magic_shapes.py`): `thread imbue thread=` and `pull=`
  resolve a thread by its own name or its anchor's name (a Gift thread by the Gift's name), or
  its number; a name that fits two threads (including one thread's own name and another's
  anchor) is refused with each candidate's number, and `threads` prints `[number N]` for a
  thread whose names another shares.  A crossing (#4458) fires only its
  narrative beat; what it offers is thread perks. `threads perks <thread>` prints
  the thread's perk screen (the counters line "N perk points earned · N perk points spent · N
  perk points free", then Owned and Available, each perk with its `[number N]`) from
  `thread_perk_listing`, the same read the web panel uses. `threads perk buy <thread> = <perk> [name=<words>]`,
  `threads perk refund <thread> = <perk>` and `threads perk rename <thread> = <perk>
  name=<words>` run `BuyThreadPerkAction`, `RefundThreadPerkAction` and
  `RenameThreadPerkAction` (`actions/definitions/thread_perks.py`), read through forms;
  `threads` and `threads perks <thread>` are the thin `ListThreadsAction` and
  `ThreadPerkListingAction`. A perk is named by its name or its number, and a name
  that fits two perks is refused with each number; one the thread is not offered is `'<x>' not
  found.`. A rename keeps the description already written.
  The command moved from `func` to `_execute` so a `CommandError` prints as a red note. No business
  logic in the command.
- **`resonance.py`**: `CmdResonance` (`resonance`, #2032) — read-only spendable-resonance
  visibility. Bare `resonance` lists claimed resonances (balance + lifetime earned) via
  `_build_magic_resonances` (`world/character_sheets/serializers.py`, the same builder
  `sheet/magic` reads — no parallel query pipeline); `resonance history [<name>]` shows the
  caller's last 10 `ResonanceGrant` rows (newest first, source label), optionally narrowed to
  one resonance, via `resonance_grant_history_for_sheet`
  (`world/magic/services/gain.py`) — mirrors `ResonanceGrantViewSet`'s ordering. No business
  logic in the command.
- **`combat.py`**: Two commands sharing a `_CombatCommandMixin` (provides
  `_combat_participant_or_none`). Both subclass `DispatchCommand`
  — business logic lives entirely in the dispatcher and service layer, never in the command.
  - `CmdDeclareTechnique` (`cast`, alias `declare`) — unified scene-adaptive
    technique cast (#1351/#1330); thin `DispatchCommand` that reads
    `cast <technique> [at <name>] [effort=<level>]
    [pull=<thread>[:<resonance>][,…]] [burn=<resonance>:<n>[,…]] [tier=<1-3>] [beseech=<n>]
    [givein=<resonance>:<tier>] [variant=<resonance>] [position=<position>] [first=<position>]
    [second=<position>] [wound=<n>]`, with the switches `/secondary`, `/openly`, `/base` and
    `/soulfray`, and emits a SCENE_ADAPTIVE `ActionRef` keyed to `"cast_technique"`. Outside combat:
    runs `CastTechniqueAction.execute()` immediately (non-combat cast via
    `request_technique_cast`). In a DECLARING round: calls
    `CastTechniqueAction.round_declaration()` which builds a `CombatRoundAction`
    declaration row.

    **Thread-pull params** (`pull=` / `burn=` / `tier=` / `beseech=`) are inputs of the action
    (`actions/definitions/pull_inputs.py`). The pull rides the `cast` or `clash`
    declaration — there is no standalone `pull` verb. In combat, one pull is allowed per
    round (a second attempt surfaces `PULL_ALREADY_COMMITTED`). `pull=` lists comma-separated
    thread names or ids, each optionally `<thread>:<resonance>` (`pull=Loom Strand:Ember`,
    #5123) to name the held resonance that pays for that thread: a bare thread is paid by its
    leading resonance, and an unknown resonance or one the character does not hold is refused
    in words (the `HeldResonance` shape in `actions/definitions/magic_shapes.py`, the one lookup `imbue
    resonance=` shares) with nothing charged. A standalone `combat pull <tier>=<thread>[:<resonance>][,...]`
    reads the same way. `burn=<resonance>:<points>[,...]` names each resonance the burn
    takes from (players read "burn"; `resonance=` is refused); `tier=` is 1, 2, or 3
    (default 1). Effects that don't apply to the current context are silently applied as
    far as they fit; the declaration is refused without charge only if none apply
    (inert-effect rule).

    **`beseech=N` (#1718)** — an optional emergency thread-bond draw riding the same
    `pull=` declaration. When the pulled thread is a COURT-covenant
    COVENANT_ROLE thread, `N` is requested as a temporary bonus to that thread's
    effective level for THIS pull's resolution only (never persisted to `Thread.level`).
    Rolls the shared Court-grant petition check (`world.combat.pull_helpers
    ._resolve_emergency_draw`); on success the bonus is clamped so it may exceed the
    servant's current `court_grant_ceiling` by at most `CourtGrantConfig
    .emergency_draw_max_bonus`, and any amount past the ceiling incurs debt via
    `incur_npc_debt`; on failure the pull still commits with no bonus. Works whether or
    not the Court master is present — it draws on the servant's own bond, not a live
    negotiation. Every attempt records `record_petition_outcome`. **Combat or
    non-combat**: both entry points call the identical combat-agnostic
    `_resolve_emergency_draw(sheet, cast_pull)` helper (it takes no
    `CombatEncounter`/`CombatParticipant`) — the in-combat commit
    (`commit_combat_pull`) and the non-combat charge
    (`world.magic.services.techniques._charge_cast_pull`, reached via
    `request_technique_cast`) each call it directly before
    `spend_resonance_for_pull`, so a standalone `cast <technique>
    pull=<thread>:<resonance> beseech=N` outside any encounter rolls the
    same petition check and gets the same bonus/debt treatment.

    **Giving in** (`givein=<resonance>:<tier>`, #1454, #5124), as in `givein=Wrath:lose yourself`: the resonance is resolved by name,
    the `FuryTier` by name or depth. It injects
    `fury_commitment_id` / `fury_resonance_id` into the dispatch kwargs, which `round_declaration`
    forwards onto the `CombatRoundAction`; `resolve_combat_technique` consumes them: the tier
    is control she surrenders for the rest of the engagement, her control roll decides the
    intensity it buys, and a Berserk tier applies Berserk (#4738). The caster is told
    "You surrender N control: intensity +M."; bare `combat` lists the tiers as
    "<name>: surrender N control (Berserk)". A soulfray-risky cast is asked at
    declaration via the `accept soulfray` / `decline soulfray` offer flow (decline = free
    re-declare); `cast/soulfray` agrees in advance.

    **Target resolution** (`at <name>`) branches on context and on the technique's authored
    `derive_target_relationship`:
    - Combat context + `ENEMY` relationship → `CombatOpponent` pk → `focused_opponent_target_id`
    - Combat context + `ALLY`/`SELF` relationship → `CombatParticipant` pk → `focused_ally_target_id`
    - Non-combat context → `Persona` pk → `target_persona_id`

    **`/secondary` switch** — `cast/secondary <technique>` declares a passive action. The technique's `action_category` derives the passive
    slot (PHYSICAL → `passive-physical`, SOCIAL → `passive-social`, MENTAL → `passive-mental`),
    which is passed as `action_slot` in both the `ActionRef` and the dispatch kwargs so
    `round_declaration` writes to the correct passive slot rather than the focused slot.
  - `CmdClashCommit` (`clash`) — commit a technique + optional strain + optional pull
    to an active Clash during a DECLARING round (#1451/#1455); parses
    `clash <opponent> with <technique> [effort=<n>]
    [pull=<thread>[:<resonance>][,…]] [burn=<resonance>:<n>[,…]] [tier=<1-3>] [beseech=<n>]`,
    resolves the `Clash` by NPC opponent name
    (`Clash.objects.filter(npc_opponent__name__iexact=...)`),
    and emits a COMBAT `ActionRef` with `clash_id=clash.pk` +
    `clash_action_slot=FOCUSED`. The dispatcher routes to `_dispatch_clash_contribution`
    which calls `declare_clash_contribution` (writes a `ClashContributionDeclaration`
    consumed by `_resolve_clashes` in the round post-pass). `effort=<n>` adds
    steps of effort to the roll and to the anima cost. Pull params are the ones `cast` takes.
- **`combat_maneuvers.py`**: `CmdCombat` (`combat`, #1453/#1452, Succor #1744, USE_ITEM #2120)
  — the shared-verb namespace. One command routes a leading subverb (`combat flee` /
  `cover <ally>` / `interpose [ally]` / `succor <ally>` / `use <item> [on <target>]` / `join` /
  `leave` / `ready` / `combo <name>` / `combos` / `revert` /
  `yield` / `demoralize <opponent>` / `taunt <who>` / `parley <opponent>` / `mark <opponent>` /
  `dodge [<place>]` / `dodgewith <technique>` / `dodgedefault <technique>` / `autopull <off|tier>` /
  `pull <tier>=<thread>` / `charge <opponent> with <technique>` / `joust [with] <technique>` /
  `await <technique>` / `engage <opponent>` / `disengage` / `strike` / `rally` / `digdeep`) to a REGISTRY `ActionRef` and dispatches through `dispatch_player_action` — the same
  seam the web `CombatEncounterViewSet` uses. `use <item> [on <target>]` (#2120) mirrors
  `CmdUse`'s ` on ` grammar; the item name resolves against the caller's held items inside
  `UseItemManeuverAction` (key `combat_use`), and the target clause resolves an active ally
  first, then an active opponent. `ready` (#2120) additionally
  early-resolves the round in `PaceMode.READY` encounters once every ACTIVE participant is
  ready (`maybe_resolve_on_ready`). Bare `combat` prints a status hub — anima +
  soulfray stage (+ a `Pressure:` line of intensity, control and Fury surrendered, the Fury
  tier ladder, the declared tier and Berserk when in an active round) alongside the declared action —
  mirroring the resource/risk visibility the web combat panel will show (#1543). Verbs are
  namespaced — not bare top-level keys — to avoid exit/channel/alias collisions (mirrors
  `CmdRitual`'s `ritual <subverb>` routing). Each verb wraps an existing
  combat service via its Action in `actions/definitions/combat_maneuvers.py`; `yield` reuses
  the existing `YieldAction`. `succor <ally>` always names a specific ally to shelter from
  environmental hazards this round (resolved at round-tick DoT application, not declaration).
  `strike <opp> [with <weapon>]` (#4858) declares a basic Strike (`combat_strike`), bare-handed
  with no `with` clause; `CmdStrike` (key `strike`) is the same subverb as a top-level verb,
  the one exception to the namespacing above, because the Strike is every character's basic
  attack (the demo's telnet screen types `strike bandit with rapier`).
  `rally <ally>[=<resonance>]` and the top-level `rally <name>` reach the one Rally action
  (key `rally`, #5353): in a fight it declares the round's Rally, which also steadies a
  compelled ally (there is no steady plan any more, ADR-5347-D); outside a fight it rolls at
  once. **Compulsion warning (#4802):** when a declare command (`_CombatCommandMixin`
  in `commands/combat.py`) lands a round action that goes against the caller's compulsion, it
  prints one line before the usual confirmation: `Against <condition>: [<check> · <difficulty
  word> (<rank gap>)]. If it fails, you attack instead.` (`world.combat.compulsion.compulsion_warning`,
  the resist roll's `card_text`: the check, the chart's difficulty word and the whole rank gap,
  never a point number).
  An attack, a plan, a mark, a secondary passive cast or a clash contribution prints nothing
  (`_declares_a_round_action`), and the resist and steadying roll lines arrive with the round
  output. Nothing is refused: the warning is information, and the roll happens at the round lock.
- **`battle.py`**: `CmdBattle` (`battle`, #1592/#1710/#1712/#1713/#1715/#2010/#2007) — the
  large-scale-battle namespace. One `ArxCommand` routes a leading subverb (`battle declare
  strike/support/rescue/rout/rally/repel/hold/breach/fortify/set_environment/move/reposition
  ... with <technique>` / `battle duel <front> vs <boss name> pool=<threat pool>` / `round` /
  `resolve` / `conclude` / `join <place>` / `encounters` / `encounter open <place>`) to REGISTRY actions in `actions/definitions/battles.py`,
  all via `Action().run()` directly. GM staging subverbs (#2010 — turn a catalog pick into a live
  Battle): `battle create <name> [risk=<level>] [map=<blueprint>]` → `CreateBattleAction`;
  `battle stage <blueprint>` (`battle/replace stage` to restage) → `StageBattleMapAction`; `battle spawn <template>
  [count=N] [at <front>] side=<role>` → `SpawnBattleUnitsAction`; `battle enlist
  <character> = <side>[, <front>]` → `EnlistBattleParticipantAction`; `battle maps [<term>]`
  / `battle units [<term>]` → `BrowseBattleCatalogAction` — both subverbs search BOTH
  catalogs (blueprints + templates); there is no kind filter.
  See `docs/systems/battles.md#staging-2010` for the full contract. Bare
  `battle` prints a status hub (battle name, side VP, front, current round).
  All 12 `declare` kinds share one dispatch (a `dict[str, Callable]` lookup, not an if/elif
  chain): `strike`/`rout` resolve a named unit on either side (ACTIVE only) or accept
  `side`/`place <name>` for command-tier-gated SIDE/PLACE-scope fan-out (#1710); `rally`
  mirrors that against the declarant's own side only, also matching ROUTED units (the point
  of rallying); `support`/`rescue` name an ally; `repel`/`hold` are PLACE-scope only
  (`place <name>` required); `breach`/`fortify` target a specific `Fortification` by
  `place <name> fortification <wall|gate|battlement>` (#1713 — the extra kind token
  disambiguates since a front may hold multiple structures and `Fortification` has no
  name of its own); `set_environment` casts battlefield weather (#1715) — the technique
  carries `target_weather_type`, so no weather argument is parsed; omitting a target casts
  at BATTLE scope (SUPREME command_tier gated), or `place <name>` narrows it to a
  PLACE-scope local exception; `move <place>` self-moves to a different front, `move <unit>
  to <place>` is a command-tier-gated commander's order, and `move withdraw` leaves the
  battle entirely (#2007); `reposition <place> <dx> <dy>` moves a vehicle the caller commands
  by the given delta, clamped to its SPEED capability at resolution (#1714, telnet parity
  closed by #2007). Subverbs are namespaced — not bare top-level keys — to avoid
  exit/channel/alias collisions (mirrors `CmdCombat`/`CmdDuel`). No business logic in the
  command.
- **`duels.py`**: `CmdDuel` (`duel`, #1492) — the PC-vs-PC duel-lifecycle namespace. One command
  routes a leading subverb (`duel challenge <name>` / `accept [id]` / `decline [id]` /
  `withdraw [id]` / `risk`) to a REGISTRY `ActionRef` and dispatches through `dispatch_player_action` —
  the same seam the web uses — reaching the already-built duel Actions in
  `actions/definitions/duels.py`. Bare `duel` prints a status hub. The optional `[id]` selects a specific pending challenge (the #1180 threaded-inbox path); without
  it the action falls back to the actor's single pending challenge. No business logic in the command.
  `accept`/`decline` are also the consent step for a GM-initiated lethal duel (#3068,
  `encounter duel` — see `encounter.py`): `AcceptChallengeAction` reuses the exact same
  code path — `world.combat.duels.accept_challenge` branches on `DuelChallenge.is_lethal` to
  call `create_lethal_duel` instead of `create_pvp_duel` — so no new player-facing verb exists
  for the lethal case, only a new challenge *shape* the existing one already carries.
- **`consent_preferences.py`**: `CmdConsent` (`consent`, #1487) — the social-consent preference
  namespace. Routes a leading subverb (`consent on|off`, `consent category <key>=<mode>`,
  `consent whitelist add <name> to <category>`, `consent whitelist remove <name> from <category>`,
  `consent whitelist list [category]`, `consent blacklist add|remove|list`) to REGISTRY `ActionRef`s and dispatches through
  `dispatch_player_action` — the same seam the web uses — reaching the already-built consent
  Actions in `actions/definitions/consent_preferences.py`
  (`set_social_consent_preference` / `set_social_consent_category_rule` /
  `add_social_consent_whitelist` / `remove_social_consent_whitelist`). Bare `consent` and
  `consent whitelist list [category]` render the caller's social-consent summary; `consent
  modes` explains each mode. `func` routes through `_route` and sends a `CommandError` the
  way `DispatchCommand.func` does (#3657 tranche 18: the summary's "You have no character
  identity." was raised past the handler for a sheetless character). The summary, the
  modes, every usage, the lists and a category rule set and reverted are typed in
  `integration_tests/test_minding_your_own_affairs_journeys.py` (`SettingHerTerms`); the
  modes' effect on a carry is `test_membership_and_consent_journeys.py`'s. The hand-built
  `tests/test_consent_preferences.py` is gone.
- **`endorse.py`** (#5350): `CmdPoses` (`endorse poses`) and `CmdEndorse` (`endorse`) are forms of
  the endorsement actions: `ListEndorseablePosesAction`, `PoseEndorseAction`,
  `SceneEntryEndorseAction`, `StylePresentationEndorseAction`, `AnswerPoseProposalAction`,
  `DeclinePoseProposalAction` and `WithdrawPoseEndorsementAction`. The lines are `endorse pose <face>`,
  `endorse entry <face>`, `endorse style <face>` and `endorse accept|decline|withdraw <face>`. `endorse poses <char>` lists
  endorseable poses in the current scene.
  **A typed name is a face (#5403).** `<face>` is a `PersonSeen` input, so a typed name is the face
  named, and the poses read are that face's, numbered per face. A face not worn now is reached by
  nobody who cannot know it. A pose number is typed `pose=N` (the first when none is typed) and the
  resonance `resonance=<name>`; the preview of a pose whose author reached for a resonance is
  committed with the `/confirm` switch (`endorse/confirm pose <char>`). The actions find the active
  scene from the caller's room (`get_active_scene`, #1340). The REST create views still name the pose,
  or the sheet and scene, by row, which the same actions read. 
- **`fashion.py`**: `CmdJudgePresentation` (`showcase judge`) — telnet face of
  `JudgePresentationAction`; parses `showcase judge <presentation_id>` (#1340).
- **`missions.py`**: `CmdMission` (`mission`, #1349, #5350) — the mission play namespace. Every
  sub-verb reads its line through a form and reaches an action in
  `actions/definitions/mission_commands.py`, which calls the mission play services in
  `world.missions.services.play` (+ `journal`, `run`, `report`, `boards`, `opportunities`),
  the *same* functions the web `MissionJournalViewSet` calls. A mission or an invite is typed by
  the number the journal prints and only the character's own is found (`RowByNumber`): another
  character's number reads `'<n>' not found.` like one nobody holds. Bare `mission` and
  `mission list` show the journal (+ pending invites and summonses); `mission beat <mission>`
  renders the current beat's numbered options; `mission resolve <mission> option=<n>
  [invoke=<being>] [line=<words>]` and `mission abandon <mission>` drive the single-player path;
  `mission pick <mission> option=<n> [invoke=<being>] [line=<words>]`, `mission vote <mission>
  option=<n>` and `mission support <mission> option=<n>` drive the two-stage group decision;
  `mission invite <target> to <mission>` invites a co-located character (the face typed is the
  face invited, #5403); `mission accept <invite>` / `mission decline <invite>` answer an
  invitation; `mission report <mission> style=<humble|accurate|mostly_accurate|embellished>`
  (#1753) closes out a RESOLVED run at a co-located report-to Functionary (#1766);
  `mission tale <mission>=<words>` writes the epilogue; `mission take <n>` accepts a posting of
  the room's notice board and `mission opportunities` lists what is on offer. The options are
  the ordinal `mission beat` prints (the list already fans out per `ChallengeApproach`, so the
  ordinal carries the approach). `invoke=<being>` and `line=<words>` read as on `check`. Typed in `integration_tests/test_granting_and_staging_journeys.py`
  (`InvitingToAMission`), `test_mission_option_results_journeys.py`, `test_trials_journeys.py`
  and `test_mission_commands_journeys.py`.
- **`react.py`**: `CmdReact` (`react`, #1341) — the reaction/favorite namespace. One command reads
  forms: `react favorite <face> [pose=<n>]` → `FavoritePoseAction`;
  `react emoji <face> emoji=<emoji> [pose=<n>]` → `EmojiPoseAction`; `react entrance|kudos|spread|witness
  <face> [choice=<choice>] [pose=<n>]` → one action each; bare `react` lists open reactable events in
  the current scene. Shared by telnet + the web viewsets; no business logic in the command.
- **`gemit.py`**: `CmdGemit` (`gemit`, staff-only `perm(Admin)`, #1450) — the *push* face of the
  public-reaction center. Thin over `world.narrative.services.broadcast_gemit` (the same service the
  web gemit endpoint calls). Broadcasts a **hand-authored, verbatim** message (colour codes and all)
  to a *reach*: `gemit <msg>` (game-wide), `gemit society <a>,<b>=<msg>`, or `gemit org <a>,<b>=<msg>`
  (the slash spellings work too) (members of those societies/orgs, by active persona). No body is ever generated. Player/
  covenant-targeted story emits are a separate, non-public tool — not this command.
- **`gm_ops.py`**: `CmdGMDashboard` (`gm`, alias `gmdashboard`) reads every sub-verb through a
  form (#5350) and reaches a thin action: `gm`/`gm dashboard` (`GMDashboardAction`, #2004, the
  GM's queue/tables/evidence read-out), `gm claim <request_id>`, and the GM adjudication
  toolkit (#2118). A character is one in the GM's own room, found as a GM tool finds one (a
  masked character also by real name, for a GM who holds the action's standing); the web GM
  panel still sends the character's number as `target`. `gm check find <term>` and bare `gm
  check` list the catalog (`FindCatalogChecksAction`); `gm check <character> for
  <check>=<difficulty> [edge=<reason>] [setback=<reason>]` rolls one (`InvokeCatalogCheckAction`;
  the check is a catalog row found by name or number, the difficulty a word); `gm award
  <character> xp=<n> | dev=<trait> amount=<n> | hare=<organization> | stat=<trait> |
  technique=<name>` with `[reason=<text>]` (`GMAwardAction`; `hare=` mints a Golden Hare via
  `mint_favor_token`, #2428, and its `reason=` becomes the token's `provenance_note`); `gm
  condition <character> condition=<name> [severity=<n>] [duration=<n>] [note=<text>]`
  (`GMApplyConditionAction`) and `gm condition remove <character> condition=<name>
  reason=<text>` (`GMRemoveConditionAction`); `gm dramatic <character> reason=<text>`
  (`GMTriggerDramaticBeatAction`); `gm suggest <kind>=<text>`
  (`SubmitCatalogSuggestionAction`); `gm trap list|arm <id>|disarm <id>`; `gm summon
  <character>` (`SummonPlayerAction`, the one tool that reaches a player anywhere); `gm npc
  name=<name> [description=<text>] [preset=<name>]` (`MintStoryNPCAction`). Every player path of
  `gm check`, `gm award` and `gm condition` (with `remove`) is typed through the handler in
  `integration_tests/test_refereeing_the_table_journeys.py` (#3657 tranche 7); `gm trap` and
  `gm npc` are in `test_minding_the_gm_desk_journeys.py`; the hand-built
  `tests/test_gm_ops_adjudication.py` keeps only `gm dramatic` for the combat group. `gm idle`
  stays its own command (staff only); the command refuses `gm idle` from anyone else as an
  unknown command before it reads any form. `gm prompts` (#4101, `ListGMPromptsAction`)
  lists the caller's PENDING/NARRATED
  GM prompts for the scene active where they stand, via `visible_prompts_for_location`,
  the one visibility source the REST queue also reads, so a muted GM or one standing
  outside any scene sees the same thing on both faces. `gm prompt send <id>`
  (`SendGMPromptDefaultsAction`) narrates
  whichever of a prompt's two authored defaults (room, private) isn't already covered
  through the linked `EmitAction`/`PemitAction`, then closes the prompt: a GM never
  needs a separate `done` for a prompt sent this way. `gm prompt dismiss <id>` /
  `gm prompt done <id>` close a prompt directly (`done` is the GM-facing name for
  closing one that has already been narrated, same backend close, `DismissGMPromptAction`).
  `gm prompts` labels each row with the verbs that resolve it: a dramatic-moment row names
  `moment confirm|dismiss <id>`, since `gm prompt` closes narration kinds only. A standoff
  proposal row (#4354) names `gm prompt confirm|hold <id>` and `gm prompt override <id>=<reason>`
  (`gm_standoff_confirm`/`_hold`/`_override`), and `gm standoff shake|steady
  <group id or name>=<reason>` is the GM morale control (`gm_standoff_shake`/`_steady`, thin
  subclasses of `gm_standoff_morale`). A being answer
  row (#4333 slice 4, a stewarded being's closed pledge) names `gm prompt answer <id>`: bare, it
  lists the being's answers at or below the tier (`answer=<id>`), whether the GM's own text is
  allowed (`text=<words> [clue=<id>]`, Success and above) and the catalogue clues;
  `AnswerBeingPromptAction` (`gm_being_answer`) sends it. `gm prompt dismiss <id>` draws an
  authored answer. Bare
  `standoff` outside the encounter shows a scene GM the GM view and anyone else the public
  summary. `CmdStandoff` reads its lines through forms (#5350): `standoff read <group> [about
  <focus>]`, `press <approach> on <group>`, `display <technique> on <group>` (`/soulfray` accepts
  the Soulfray risk), `terms <terms> to <group>`, `share <angle> about <group>`, `fight`, and
  `profile`, `profile optin|optout`, `profile cause <cause>`, `profile drive <drive>
  [strength=minor|major|defining]` and `profile drop <drive>`. Each profile change is its own
  thin action over `StandoffProfileAction` (`standoff_opt_in`, `standoff_opt_out`,
  `standoff_cause`, `standoff_drive`, `standoff_drop_drive`); the summary and profile listings
  are `StandoffSummaryAction` and `StandoffProfileShowAction`. A group is found by its name, the
  start or a word of it, or its number; outside a standoff a typed group is `'<x>' not found.`.
  `gm suggest <kind>=<text>` (#2127 — `kind` one of
  `new_situation`/`check_fit`/`difficulty_guide`/`pool_guide`/`other`) dispatches
  `SubmitCatalogSuggestionAction` (`actions/definitions/gm_catalog.py`), gated
  `MinimumGMLevelPrerequisite(GMLevel.STARTING)` plus a `proposal_kind` tier check
  against the caller's `GMLevel` (`PROPOSAL_KIND_MIN_LEVEL`) — refuses a below-tier
  kind with a level-appropriate message; creates a `CatalogSuggestion` routed to the
  same staff inbox `GMApplication` uses. `CmdGMIdle` (`gm idle`, staff-only
  `perm(Admin)`) — idle GM tables. No business logic in the command; permission
  gating (`IsSceneGMPrerequisite` + `MinimumGMLevelPrerequisite` where applicable)
  lives entirely in the Actions.
- **`gm_tables.py`**: `CmdGMTable` (`gm table`, #1505) — basic telnet parity for GM-table admin
  (the React `frontend/src/tables/` module is the primary surface). Thin over `world.gm.services`,
  subverb-dispatched: `gm table [list]`, `gm table create <name> [description=<words>]`, `gm table members <id>`,
  `gm table invite <id>=<persona>`, `gm table kick <membership-id>`, `gm table archive <id>`,
  `gm table transfer <id>=<account>`. **Authorization mirrors the web exactly** so telnet can't
  escalate: create/list/members/invite/kick are table-owner (GM) ops gated on
  `account.gm_profile == table.gm`; `archive` + `transfer` are staff-only (the web gates both behind
  `IsAdminUser`). No business logic in the command. Every subverb and gate is typed through
  the handler in `integration_tests/test_minding_the_gm_desk_journeys.py` (`KeepingATable`,
  #3657 tranche 11; the hand-built `tests/test_gmtable_command.py` is gone), as are `gm trust`
  (`TrustingAGM`; `tests/test_gmtrust_command.py`, whose callers were mocks, gone), `gm prompts`
  and `gm prompt send|dismiss|done` with `emit/prompt` and `pemit/prompt` (`AnsweringAPrompt`;
  `tests/test_gm_prompt_commands.py` gone), `moment` (`SuggestingADramaticMoment`;
  `tests/test_moment_command.py` gone) and `gemit` (`ProclaimingToTheRealm`;
  `tests/test_gemit_command.py` gone). A new GM desk verb gets its lines there.
- **`gmtrust.py`**: `CmdGMTrust` (`gm trust`, #2000) — the GM trust-ladder namespace. Subverb-dispatched:
  `gm trust show [account]` (self-service; naming another account is staff-only), `gm trust evidence
  <account>` (staff-only aggregate track record), `gm trust promote <account>=<level> reason=<why>`
  (staff-only level change — `reason` is required and may not be blank, mirroring the web
  `PromoteGMInputSerializer`; the level text may be a multi-word label like `Junior GM`, matched
  case-insensitively against both `GMLevel` values and labels). Thin over `world.gm.services`
  (`promote_gm` / `gm_evidence_summary`) — the same functions `GMProfileViewSet.promote` /
  `GMProfileViewSet.evidence` call. No business logic in the command.
- **`locations.py`**: `CmdRoom` (`room`, aliases `build` + legacy `manageroom`; #1470 editor +
  #670 Room Builder) — the room family, read through forms (#5350): one small verb per
  switch, each a thin action. `room/name <name>` → `RenameRoomAction`, `room/desc <text>` (or `room/description`) →
  `DescribeRoomAction`, `room/restore` brings a dropped room back, `room/public public|private` → `SetRoomListingAction` (all
  `RoomEditAction` narrowed to one required field; the web keeps sending `edit_room`);
  `room/dig <direction>=<name> [like=<room>] [size=<size>]` → `DigRoomAction`; `room/size
  <size>` → `ResizeRoomAction`; `room/drop` shows what dropping does and `room/drop/confirm`
  → `DropRoomAction` over `RemoveRoomAction`; `room/addexit <room> there=<name>
  back=<name>` → `LinkRoomsAction`; `room/removeexit <exit>` / `room/renameexit
  <exit>=<name>` → the exit actions; `room/home` → `SetPrimaryHomeAction` (owner-or-tenant
  standing, #2036); `room/aura <resonance>` / `room/aura clear <resonance>` →
  `TagRoomResonanceAction`/`UntagRoomResonanceAction` (#2036; tagging requires the caller has
  claimed that resonance); `room/tenant <char>`, `room/key <char>` and `room/trustee <char>`
  → `AssignRoomTenantAction`, `AssignRoomKeyAction`, `AssignRoomTrusteeAction` (the three
  rungs, #3902); `room/evict <char>` → `EvictFromRoomAction` (takes the strongest grant the
  person holds here and ends it through `EndRoomTenancyAction`); `room/extend <units>` →
  `StartExtensionAction`; `room/decorate[/here] <template>` →
  `CommissionDecorationAction`; `room/style <name>` → `SetBuildingStyleAction` (#1469,
  knowledge-gated throwback tier); `room/fixture <kind>` / `room/removefixture <kind>` → the
  #1514 comfort-fixture actions; `room/renovate <kind name or id>` →
  `StartBuildingRenovationAction`; `room/map [floor=<n>]` → `RoomMapAction` (a read-only
  ASCII floor map, `world.buildings.map_render`); the #1930 condition family `room/settle`
  / `room/refurbish` / `room/prepare` → `SettleBuildingArrearsAction`/
  `RefurbishBuildingAction`/`PrepareBuildingAction` (bare = owner-only status + cost quote;
  the `/confirm` switch pays — for prepare it commissions the BUILDING_PREPARATION cleanup
  project, then `project/donate` / `project/check` carry it) and `room/ultraupkeep` →
  `ToggleUltraUpkeepAction`. A room, exit, size, style, fixture kind, building kind,
  decoration template, resonance or character is found by name (any case, or the start of
  one) or by number, and one that finds nothing is the shared "'<typed>' not found." The
  actions read the room the web canvas names (`room_id`) through an optional `room` input, so
  an exit or a sibling room is looked up where the canvas points, not where she stands; the
  web sends the exit as `exit_id`, the far room of a link as `to_room_id` and a length of
  extension as `units`. Permissions by relationship (owner structural / tenant
  redescribe+home), gated in actions + services. No business logic in the command. Every verb
  is typed as the owner, a tenant and a stranger in
  `integration_tests/test_shaping_the_house_journeys.py` (`ShapingTheHouse`,
  `KeepingTheHousehold`, `KeepingTheHouseUp`), and `room/aura` there too. A new `room` switch
  gets its lines in that journey module.
- **`kindled_resonances.py`** (#5124): `CmdKindledResonances` (`resonance kindled`, separate from the
  bare `resonance` balances command; `ShowKindledResonancesAction`, #5350) prints each held resonance with its affinity and the strength
  word alone ("Blazing") or "Not kindled", then the reasons, from `kindled_resonances_now`. Never a number. Since
  #5177 it also refreshes the character's impulses (`refresh_impulses_for_character`) and lists them
  after a blank line ("Intrusive Thoughts: Ruin - here now", the reasons, the resonance's impulse words).
- **`reflection.py`** (#5124, #5177): `CmdReflect` (`reflect`) lists what a character can reflect on, the
  unsettling resonance by name, each unreflected deed by the number shown (a kindled deed or a
  succumbing), and the Mire they carry for each Sinner (`mire:<Sinner>`, with what it takes); `pose/reflect
  <deed number, resonance or mire:Sinner>:<choice>=<text>` and `journal/reflect on=<target>
  choice=<choice> title=<text> body=<text> [tags=] [about=]` (`/public` publishes) take the reflection with the writing, where the
  choice is `embrace` or `disown` for a deed or a resonance and `absolve`, `condemn` or `succumb` for a
  burden (the other kind's choice is refused before the pose posts)
  (`CmdPose` reads the line through forms, an unknown switch prints its usage lines). The pose's
  `reflection` input is a pair, `<target>:<choice>`, found by `ReflectionSubject`
  (`actions/definitions/pose_inputs.py`: the poser's deed by number, a resonance by name, or
  `mire:<Sinner>`) and written under the action's `reflect_*` kwargs by `reflection_wire`; the service
  refuses a target that cannot be reflected on. A line in the old spelling (`pose/reflect 3=embrace ...`) is
  refused for the missing choice and nothing posts. Thin. Typed in
  `integration_tests/test_reflection_journeys.py` and, for burdens,
  `integration_tests/test_mire_settling_journeys.py`.
- **Sineating** (#5177; `sineating.py`, `social/soul_tether.py`, `evennia_overrides/communication.py`).
  Sineating is a pose: `pose/entreat <sineater>:<units>=<text>` is the Sinner's plea and `pose/sineat
  <sinner>:<units>=<text>` is the Sineater's ritual. The pose's `entreat` and `sineat` inputs are pairs of a
  person here and a whole number, and `entreat_wire` and `sineat_wire` (`actions/definitions/pose_inputs.py`)
  write them as the pose action's `sineating_role`, `sineating_partner_id` and `sineating_units` kwargs. A pose carries one reflection
  or one Sineating, not both. No game logic lives in the command: `PoseAction` checks the plea or the
  ritual before the pose posts (`pending_sineating_from`) and carries it out after
  (`run_pose_sineating`, which runs `EntreatSineatingAction` or `PerformSineatingAction`), so a refusal
  posts no pose. `CmdSineater` (`sineater`): `sineater pleas` lists the pleas waiting and what the
  Sineater carries per Sinner (`mire_carried_by`); `sineater decline <sinner>` runs
  `DeclineSineatingAction`; `sineater brace <sinner> [sins=<n>]` answers a stage-advance bonus offer
   (`sins=0` declines); `sineater rescue
  <sinner>` performs the rescue. `CmdTether` (`tether`): `tether burden|bear <partner> resonance=<name>`
  drafts the `accept_soul_tether` ritual session and invites the partner (`draft_ritual_session`, the
  same function `ritual draft` uses); it forms nothing by itself (#5479). The partner types `ritual join
  <id> role=sinner|sineater` and the one who asked types `ritual fire <id>`. `tether dissolve` ends the
  bond.  Typed in
  `integration_tests/test_sineating_journeys.py` and, for forming,
  `integration_tests/test_soul_tether_consent_journeys.py`; brace, rescue and dissolve by hand in
  `commands/tests/test_soul_tether_e2e.py`.
- **Reaching** (#5308; `evennia_overrides/communication.py`). `pose/reach <resonance>=<text>` poses and
  names the resonance the pose reaches for, in her aura or not (a resonance found by name or the start of
  one; a name that matches none is `'<typed>' not found.` and nothing posts). It stands alone: a form takes
  one switch, so another beside it matches no form and prints the usage lines. The pose's `reach` input is
  a pair, `<resonance>[:<act number>]`, and `reach_wire` (`actions/definitions/pose_inputs.py`) writes the
  pose action's `reach_resonance_id` kwarg (and `reach_act_id`); `PoseAction` checks it before
  the pose posts (`pending_reach_from`) and writes it after (`record_pending_reach`), and an endorsement of the
  pose pays that resonance. A gain from an act is a mark (#5327), which
  the telnet face names an act for. `acts` (`acts.py`, `CmdActs`) prints the character's pointable acts from
  `marking.pointable_acts` (newest first, at most 20 with a line for the rest), each as `<act id>. <label> (<age>)`
  with its suggestions or "No resonance suggested.". `pose/reach <resonance>:<act id>=<text>` (`PoseAction` checks the id
  against the character's own acts before the pose posts, so another character's act or a stale id refuses it)
  marks that act through the pose action; with no `:<id>` it is the bare reach. `endorse` answers a pick in
  `endorse.py`: `endorse pose <char> pose=N resonance=<name>` commits a pick that waits for the poser (typed again it
  changes the pick, and it has no preview on a pose that named no resonance), `endorse accept|decline <char> pose=N` is
  the poser's answer through `AnswerPoseProposalAction` or `DeclinePoseProposalAction`, and `endorse withdraw <char> pose=N` takes it back. Not on
  telnet: a GM answering someone else's pick, undo, and marking from a journal entry.
- **The Anima ritual with a partner** (#5181; `ritual.py`). `ritual anima <partner>` asks someone in the scene to
  take part in the caller's own anima ritual (`start_partner_ritual`, the same consent request the web
  scene-action create opens), tells the partner what is asked, the sentence about their fatigue and `accept` /
  `deny`. An NPC partner needs a GM (the player now playing it holds a `GMProfile`, or the scene has a GM
  participant) and then answers at once; with none the caller reads "Nobody is playing that character."
  A bare `ritual anima` is refused with "Name someone else to take part in your ritual. Usage: ritual
  anima <partner>", and so is the ritual's own name (#5280). A player partner is then asked whether the
  ritual took hold of them (the outward part of the award waits on it): `ritual endorse <performer>` or
  `ritual withhold <performer>` (`EndorseAnimaRitualAction`, the same answer as the web card). `ritual
  attune primal=<name|none> outward=<name|none>` changes the ritual's two resonance picks after their free
  first setup, for the costs staff set (`AttuneAnimaRitualAction`; a line naming only one slot reads the
  usage). Typed in `integration_tests/test_anima_ritual_partner_journeys.py` and
  `test_attuning_the_anima_ritual_journeys.py`.
- **Combat and the GM** (#5124): `combat digdeep [<resonance>]` and `combat rally <ally>[=<resonance>]`
  (`combat_maneuvers.py`) name the resonance; `stage kindle <character>=<resonance>[:<strength>]`
  (`gm_props.py`, action `stage_kindle`) kindles a resonance for the scene, gated like the other
  `stage` verbs. `stage kindle here=<resonance>[:<strength>]` kindles it for everyone here who has it in
  their aura (#5618). Typed in `integration_tests/test_kindled_dig_deep_and_rally_journeys.py` and
  `test_primal_moments_journeys.py`.
- **`gm_props.py`**: `CmdStage` (`stage`, #2503) — the GM's mid-scene improv, a
  `DispatchCommand` over `StagePropAction`/`StagePropertyAction`
  (`actions/definitions/gm_props.py`): `stage prop <item template name>` materializes a
  curated template as a holder-less prop in the room (it carries the template's default
  properties, so the affordance scan sees it at once), `stage property <property name>
  [=<target>]` tags a named object here or, with no target, the room itself; both are
  gated to the room's active scene's GM or owner, or staff, inside the actions. The
  target resolves through the shared input lookup. Typed in
  `integration_tests/test_shaping_the_house_journeys.py` (`StagingAProp`, #3657 tranche
  19), together with the web's dispatch of both and the Ignite affordance a staged torch
  offers the one character who learned the technique, graded on the real result charts;
  the hand-built `tests/test_gm_props_command.py`, which mocked the dispatch and the
  difficulty preview, is gone.
- **`projects.py`**: `CmdProject` (`project`, alias `+project`, #1574) — project status +
  contribution surface. `+project <id>` shows a project's status (progress/target, remaining
  coin to fund); `project/donate <id>=<amount>` dispatches `DonateToProjectAction` (key
  `project_donate`), debiting the caller's `CharacterPurse` and recording a MONEY
  `Contribution` via `world.projects.services.donate_to_project`. `project/check
  <id>=<method>` dispatches `CheckContributeAction` (key `project_check`) → rolls an authored
  `ContributionMethod`'s check (spending `ap_cost` AP), advancing progress on success
  (`contribute_check_to_project`); methods are keyed by `ProjectKind` (none for RANSOM →
  no check path). `project/story <id>=<text>` (`StoryContributeAction`, key `project_story`)
  records the narrative on the caller's latest contribution. The ransom flow reuses
  `donate` — a Ransom is a money-threshold Project (#1500).
- **`captivity.py`**: `CmdDemandRansom` (`gm ransom`, staff-only `perm(Admin)`, #1500) — the
  GM demand surface for the crowdfundable ransom. `gm ransom <captive>` (default amount) or
  `gm ransom <captive> = <coppers>` finds the captive's held `Captivity` and calls
  `world.captivity.ransom_project.demand_ransom_project`, raising a RANSOM `Project` in the cell
  that anyone may `project/donate` toward (freed the instant it's funded). The same service backs
  the web `DemandRansomView` (`POST /api/gm/demand-ransom/`). Thin over the service — no business
  logic in the command (mirrors `gemit`).
- **`grant_item.py`**: `CmdGrantItem` (`gm grant item`, `cmd:all()`, #707/#2117) — the ad-hoc
  narrative item grant surface. `gm grant item <character>=<item template name>` reaches
  `GrantItemAction` (key `grant_item`,
  REGISTRY backend, `actions/definitions/items.py`) through a form. The Action resolves the target by name
  (`actor.search(..., global_search=True, quiet=True)`; #3657 tranche 10: the loud search had
  sent Evennia's bare untyped "Could not find" and the action then answered nothing, so the
  web saw no refusal at all; now an absent name and several matches are the action's own
  typed lines, and a plain object is "That is not a character.") and calls
  `world.items.services.narrative_grants.grant_touchstone_item_to_character` to create one
  `ItemInstance` of the named `ItemTemplate`, held by the target's `CharacterSheet`. No shop/
  merchant system exists in this codebase — this command IS the acquisition channel for
  story-earned touchstones/reagents (a GM hand-awarding a specific item after a story beat).
  Gated on `MinimumGMLevelPrerequisite(GMLevel.JUNIOR)` (staff bypass preserved) — requires
  JUNIOR-tier GM trust or higher, not a staff flag. No business logic in the command.
- **`grant_distinction.py`**: `CmdGrantDistinction` (`gm grant distinction`, `cmd:all()`, #2037) —
  the post-CG distinction award surface. `gm grant distinction <character>=<distinction> [rank=<n>]`
  (`/remove` sheds a held one) reaches `GMAwardDistinctionAction` (key `gm_award_distinction`,
  REGISTRY backend, `actions/definitions/distinctions.py`) through a form. The Action resolves the target by
  name (`actor.search(..., global_search=True, quiet=True)`; #3657 tranche 15: an absent name
  and several matches are the action's own typed lines, as `grant_item`'s are), looks up the
  catalog `Distinction` by slug (case-insensitive, active only — never freehand), validates an
  explicit rank against `max_rank` (reject, not clamp; the sheet-update request then advances
  one rank whatever was typed, recorded open on #3657), refuses a distinction already at its
  highest rank before any XP moves (tranche 15: the no-op rank-up had charged XP and reported
  an award), and calls `world.distinctions.services.grant_distinction` (origin `GM_AWARD`) —
  the shared acquisition seam; re-awarding a held distinction ranks it up. Gated on
  `MinimumGMLevelPrerequisite(GMLevel.JUNIOR)` (staff bypass preserved). Mirrors
  `grant_item.py` exactly. No business logic in the command. The award, the rank-up, the
  ceiling, the curse laid free and lifted for XP, and every refusal are typed with real XP in
  `integration_tests/test_granting_and_staging_journeys.py` (`AwardingADistinction`; the
  hand-built `tests/test_grant_distinction.py`, whose caller's search was a `MagicMock`, is
  gone).
- **`setstage.py`**: `CmdSetStage` (`stage positions`, `cmd:all()`, #1498/#2117) — telnet face of
  `SetTheStageAction` (key `set_the_stage`, REGISTRY backend). A STARTING-tier-or-higher GM (or
  staff) caller instantiates a `PositionBlueprint` into their current room: `stage positions` shows this
  room's positions + default blueprint, `stage positions list` lists all blueprints by pk, `stage positions
  <name|id>` instantiates one, `stage positions <name|id> replace` replaces the room's existing position
  grid. Thin `ArxCommand` over `action.run()` (same seam as the web quick-action
  `_set_the_stage_actions`); gated by `MinimumGMLevelPrerequisite(GMLevel.STARTING)` (staff bypass
  preserved). No business logic in the command. The action now names what it staged ("You set
  the stage with Lone Dais: Center."; #3657 tranche 15: it had answered with no message, so
  telnet said nothing). The hub, the list, a staging by name and id, a restage, the refusals
  and the gates are typed in `integration_tests/test_granting_and_staging_journeys.py`
  (`SettingTheStage`; the hand-built `tests/test_setstage_command.py` is gone).
- **`setsituation.py`**: `CmdSetSituation` (`stage situation`, `cmd:all()`, #1895/#2117/#2127, #5350) — telnet
  face of `SetSituationAction` (key `set_situation`, REGISTRY backend), all on forms. A JUNIOR-tier-or-higher GM
  (or staff) caller instantiates an authored `SituationTemplate` (`stage situation <situation>`, found by name or
  number) into their current room. Gated by `MinimumGMLevelPrerequisite(GMLevel.JUNIOR)` (staff bypass preserved) —
  mints live `Challenge`/`ChallengeInstance` rows, one tier above bare approval. `stage situation find
  [<query>]` (#2127) extends the same command with a STARTING-tier-or-higher browse mode, mirroring
  `gm check find`'s shape: `FindSituationAction` (`actions/definitions/gm_catalog.py`)
  searches `SituationTemplate` by name/description and any matching `SituationKind`
  (breadth-filtered on `minimum_gm_level`) — read-only, never instantiates anything. `find` also
  lists matching `ChallengeTemplate`s (#2865). `stage situation challenge <template>=<target>
  [edge=<why>] [setback=<why>]` (#2865) is `PlaceChallengeAction` (key `place_challenge`) —
  place ONE authored challenge on a named thing in the room, the lightweight sibling of a full
  situation. The target runs free up to the first `edge=`/`setback=` word, so a multi-word
  name needs no quoting (a head text may be followed by named clauses, #5350); both reasons together are
  refused by the Action (one refusal message, not two). A template or situation not found is the shared
  "'<typed>' not found."; a line that begins `challenge` but names no target is shown that form's usage.
  No business logic in the command. Every form (by name and number, the
  usage, the trust gates, `find` by term, by kind and bare, `challenge` with its shifts) is
  typed through the handler in `integration_tests/test_staging_a_situation_journeys.py`
  (#3657 tranches 6 and 10; the hand-built `tests/test_setsituation_command.py` is gone).
- **`persona.py`**: `CmdPersona` (`persona`, #1347) — list, create, or switch
  faces. Bare `persona`/`persona list` renders all the caller's personas (marking the active one
  `◄ active`). `persona <name>` resolves the name among the caller's own faces
  and dispatches `SetActivePersonaAction` (key `"set_active_persona"`, REGISTRY backend) through
  `dispatch_player_action` — the same seam the web `PersonaViewSet.set_active` uses. `persona create
  <name>` (durable ESTABLISHED) and `persona mask <name>` (TEMPORARY anonymous mask, worn on
  creation) run the thin `create_persona`/`create_mask` actions over the validated `scenes.services.create_persona`/`create_mask` (#1127, #5350) — the
  same services the web `create-established`/`create-mask` actions use; staff bypass the
  ESTABLISHED cap. `persona profile <name> [concept=… quote=… background=…]` (#1270)
  views or authors a non-primary persona's **Guise Sheet** (its own fabricated bio) via
  `scenes.services.set_persona_profile` (sole mutator; PRIMARY rejected); values run free to the
  next key. Pose/sdesc reflection of the presented persona is #1109's scope, not this command.
- **`form.py`**: `CmdForm` (`form`, #1111 slice 4, #5350) — list, shift into, or revert your alternate
  selves, all on forms. Bare `form` and `form list` run `ListAlternateSelvesAction` (the active
  alt-self, `true self` if none, and the available list); `form shift <form>` runs
  `ShiftFormAction` (key `"shift_form"`), where `<form>` is a `NamedRow` of the actor's own
  alternate selves, by name or number; `form revert` runs `RevertFormAction`. A name that finds none is
  the shared not-found line, several the numbered list. The capability a shift needs is the action's
  `needs`, read after the input is found. The hub, both shifts, the revert and the compulsion roll that can
  refuse it are typed in `integration_tests/test_keeping_what_is_yours_journeys.py`
  (`TakingAnotherShape`).
- **`where.py`**: `CmdWhere` (`where`, #1463) — the public presence/navigation surface.
  Thin read over `world.areas.services.where_listing`: characters in **public** rooms,
  each with their coloured area-hierarchy path (`colored_area_path` walks `AreaClosure`,
  colouring each segment by `Area.color` with cascade-down inheritance). Private rooms /
  private RP never appear (the #1287 invariant). Colours are author-set flavour (PLACEHOLDER).
- **`travel.py`**: `CmdTravel` (`travel`, #2163) — telnet face of the "go there" auto-walk.
  `travel <character name>` resolves the target's current room and dispatches
  `TravelAction` (key `travel_to`, `actions/definitions/movement.py`); `travel stop`
  dispatches `StopTravelAction` (key `stop_travel`). Mirrors `CmdWhere`'s public-only
  scope — `find_route()` (`world.areas.positioning.travel`) routes through
  publicly-listed rooms only, hop-capped, and freely crosses Area boundaries via
  the room exit graph (#2223, ADR-0120). Overrides `func()` directly (like `CmdPosition`)
  rather than the base `ArxCommand._execute()` single-action recipe, since resolving
  the destination argument needs custom logic before dispatch. No business logic in
  the command. `TravelAction` itself gained a portal-travel branch (#2222) tried before
  the walking pathfinder — see `src/actions/CLAUDE.md` and `world/magic/CLAUDE.md`
  "Portal travel"; no command-layer change was needed since `CmdTravel` already
  dispatches the same `travel_to` action. The walk, the stop, a way that closes and
  every refusal are typed over real public rooms and exits in
  `integration_tests/test_working_the_town_journeys.py` (`WalkingAcrossTown`, #3657
  tranche 14: the action's `delay` is stood in for and each hop ticked by hand; the
  hand-built `tests/test_travel_command.py` is gone).
- **`portals.py`**: `CmdPortalAnchor` (`portal`, `cmd:all()`, #2222) — install/dissolve a
  portal anchor in the caller's current room. `portal/install <kind>=<name>` resolves
  the `PortalAnchorKind` by name (case-insensitive exact) and dispatches
  `InstallPortalAnchorAction` (key `portal_anchor_install`,
  `actions/definitions/portals.py`); `portal/dissolve [<kind>]` resolves the room's sole
  active anchor (or, given a kind, that kind's anchor) and dispatches
  `DissolvePortalAnchorAction` (key `portal_anchor_dissolve`). Switch-routed (mirrors
  `CmdRoom`'s manual switch dispatch, `locations.py`); no business logic in the command
  — kind/anchor resolution from text is the only work done here, all gating (standing,
  funds, duplicate-kind) lives in the actions/services. Both switches, every gate and the
  purse are typed through the handler in `integration_tests/test_keeping_a_house_journeys.py`
  (`OpeningAPortal`, #3657 tranche 13; the hand-built `tests/test_portals_command.py` is
  gone): a tenant installs, only the owner dissolves.
- **`evennia_overrides/client_settings.py`**: `CmdNick` and `CmdOption` (#5699), Evennia's
  commands with a check on what is typed. `evennia_extensions/nicks.py` holds a nick's limits
  (80 characters and 10 wildcards in the text it matches, 1,000 characters and 10 `$`-markers in
  its replacement, 100 nicks) and matches it in bounded time; a nick saved past a limit is not
  used. `server/conf/screen_size.py` keeps a width in 20 to 500 and a height in 5 to 500 for
  `option`, for what a client reports and for the sizes an account saved. `nick` sits
  in the `AccountCmdSet` alone and serves a character too.
- **`who.py`**: `CmdWho` (`who`, #1463) — the online roster. An account command since #5699, so a
  player with no character in play reads it too; Evennia's `who`, which lists accounts, and its
  alias `doing` are removed. Thin read over
  `world.scenes.presence.who_listing`: online characters by **active** persona with a **coarse**
  idle marker (active / idle / away — never exact, so identical idle times can't out an account's
  alts). The web game-view "Who" tab + the `/api/areas/presence/` endpoint share the same service.
- **`comfort.py`**: `CmdComfort` (`comfort`, #1514/#1522) — read-only personal-comfort glance. Leads
  with *your* comfort band + the biting reasons (`world.locations.character_comfort.character_comfort_summary`
  — room exposure minus your worn-clothing mitigation, plus injury), then the room's own comfort
  level. Clothing (esp. resonance-imbued) is what counteracts it. No action.
- **`weather.py`**: `CmdTime` (`time`, alias `weather`, #1522) — IC time + local-weather glance.
  Thin over `world.weather.services.current_conditions(room)`: shows the IC clock
  (time/phase/season) and the room's effective weather + one season/phase-appropriate emit line
  (the same data the periodic WEATHER-category echo pushes and the React widget renders).
  `weather squelch` / `weather unsquelch` toggle the player's `narrative.UserCategoryMute` on the
  WEATHER category (silences the live echo, still readable in its tab). No action.
- **`presence.py`**: `CmdAfk` (`afk`) + `CmdHide` (`offline`) + `CmdUnhide` (`online`, #1463; each a form over a thin
  action in `actions/definitions/presence.py`, #5350) — self-presence
  privacy toggles. `afk` is a transient away marker (puppet ndb → `who` shows `away`); `offline`
  toggles persistent quiet mode (`TenureDisplaySettings.appear_offline` via
  `world.roster.services.display.set_appear_offline`): off where/who + unpageable except the
  caller's `PlayerAllowList`. Viewer-scoping lives in the presence services + `CmdPage`'s gate.
  The **web equivalent** is `GET`/`PATCH /api/roster/visibility-settings/`
  (`roster.views.settings_views.VisibilitySettingsView`, #1484) — same `set_appear_offline` write,
  scoped to the player's active character; the toggle lives on the frontend `SettingsPage`.
  `offline`/`online` with their paging consequences, the unrostered refusal and the `afk` toggle
  are typed through the handler in `integration_tests/test_faces_silences_and_the_floor_journeys.py`
  (#3657 tranches 3 and 10; the hand-built `tests/test_cmd_presence.py` is gone).
- **`fatigue.py`**: `CmdRest` (`rest`, #1491) — telnet face of `RestAction`. Spend AP to wipe
  fatigue (#5381; it no longer makes the character Well-Rested); thin REGISTRY command that delegates directly to `actions.definitions.fatigue.RestAction`.
  Typed at home and away, short of AP and twice in
  `integration_tests/test_earning_your_keep_journeys.py` (`ClaimingRewards`, #3657 tranche
  12); the hand-built `tests/test_fatigue_command.py` went in tranche 14.
- **`sanctum.py`**: `CmdSanctum` (`sanctum`, #1497) — the sanctum-management namespace. One
  `DispatchCommand` routes a leading subverb to a REGISTRY `ActionRef` and dispatches through
  `dispatch_player_action` — the same seam the web `SanctumViewSet` uses — reaching the 7
  Actions in `actions/definitions/sanctum.py`. Bare `sanctum`/`sanctum status` = status hub
  (current sanctum in room, weaving wells). Grammar:
  `sanctum install <resonance> owner=<personal|covenant>`,
  `sanctum weave slot=<personal|covenant|helper>`,
  `sanctum homecoming amount=<n> [narrative=<text>]`,
  `sanctum purging <resonance> amount=<n>`,
  `sanctum dissolve`, `sanctum absorb`, `sanctum sever <thread name|id>`.
  Namespaced subverbs avoid exit/channel/alias collisions (mirrors `CmdCombat`). No
  business logic in the command.
- **`motif.py`**: `CmdMotif` (`motif`, #2030) — the player-facing Motif style-binding
  namespace. One `DispatchCommand` routes a leading subverb to a REGISTRY `ActionRef`
  and dispatches through `dispatch_player_action` — the same seam the web
  `MotifStyleViewSet` uses — reaching the 3 Actions in
  `actions/definitions/motif_style.py`. `motif bindstyle <style>=<resonance>` and
  `motif unbindstyle <style>` change the bindings. Namespaced subverbs avoid exit/channel/alias collisions (mirrors
  `CmdSanctum`). No business logic in the command. Facets (#5021):
  `motif bindfacet <facet>=<resonance>` / `motif unbindfacet <facet>=<resonance>` reach
  `actions/definitions/motif_facet.py`; the facet resolves through `find_facet`, so an
  alias or plural ("Wolves") reaches its facet. Bare `motif` lists styles and facets.
- **`companion.py`**: `CmdCompanion` (`companion`, #1918, #5350) — the companion lifecycle
  namespace, read through forms. Each sub-verb is a form that reaches an action in
  `actions/definitions/companions.py`; the inputs (`OwnCompanion`, `ARCHETYPE`, `OWNED_GIFT`,
  `PromotableOpponent`, `OrderTarget`, `OrderAlly`, `OrderAbility`) are in
  `actions/definitions/companion_inputs.py`, and each writes the row's number under the
  `<name>_id` key the web already sends, so one body serves both. Bare `companion`,
  `companion status` and `companion list` are the status hub (`ListCompanionsAction`: active
  companions and the capacity left per gift). Grammar:
  `companion bind archetype=<archetype> gift=<gift> name=<name>`, `companion release <companion>`,
  `companion fight <companion>`, `companion deploy <companion>`, `companion mount <companion>`,
  `companion dismount`, `companion emote <companion>=<text>`, and
  `companion order <companion> attack <target> [with <ability>]`,
  `companion order <companion> hold`, `companion order <companion> defend <ally>` (one thin
  action per order, `order_companion_attack`, `order_companion_hold` and
  `order_companion_defend`, each fixing the order kind; the web sends `order_companion` with
  `order_kind`). A companion is found by name or number among the active ones, so a name of
  several words needs nothing between it and the verb word. `companion promote <npc>
  archetype=<archetype> gift=<gift> name=<name>` (#4091, `PromoteSummonAction`): `<npc>` is an
  active summon or a charmed enemy in the room, including a WON_OVER enemy whose bind window is
  still open (`world.combat.won_over.bind_window_open`). An ally is found by the face worn (#5403)
  or by number. `CompanionEmoteAction` (#3294) poses as a bonded, present companion
  (`CompanionPresentPrerequisite`); authorship stays on the owner's persona and
  `Interaction.attributed_companion` is cosmetic attribution. Web parity: `POST
  /api/companions/companions/{id}/emote/`. Refusals are the shared ones: `'<typed>' not found.`
  for a companion, archetype, gift, target or ally, and the generated usage lines. The hub, a
  real Bind Attempt forced each way, emote, mount/dismount, release, the fighting verbs'
  refusals outside any fight and the promotion of a summon are typed in
  `integration_tests/test_keeping_what_is_yours_journeys.py` (`KeepingACompanion`); fight,
  deploy, order and the promotion of a charmed enemy inside a fight are in
  `integration_tests/test_a_companion_in_the_fight_journeys.py`.
- **`crafting_station.py`**: `CmdLabStation` (`lab`, #1234) — the Lab
  crafting-station namespace. One `DispatchCommand` routes a leading subverb
  (`lab install [level=<n>]` / `lab upgrade level=<n>` / `lab repair
  points=<n>`) to a REGISTRY `ActionRef` and dispatches through
  `dispatch_player_action` — the same seam the web `LabStationViewSet` uses —
  reaching `StartRoomFeatureProjectAction` / `RepairLabStationAction` in
  `actions/definitions/room_features.py`. Bare `lab` shows a status hub (level,
  durability, broken flag) for the Lab station in the caller's current room, if any.
  Mirrors `CmdSanctum`'s subverb-routing shape. No business logic in the command. The
  install, the upgrade, the repair out of a real purse and every refusal are typed as
  the room's tenant in `integration_tests/test_keeping_what_is_yours_journeys.py`
  (`KeepingALabStation`, #3657 tranche 17; the hand-built `tests/test_crafting_station.py`
  is gone). "This room has no room profile." is unreachable through the handler, since
  every room has one.
- **`ships.py`**: `CmdShip` (`ship`, #1832) — the ship namespace, a `DispatchCommand`
  routing `commission` / `upgrade` / `repair` / `status` to the Actions in
  `actions/definitions/ships.py`; bare `ship` is the hub for the ship whose deck the
  caller stands on. `ship commission ship=<name> [covenant=<name>] name=<ship name>`
  reads three clauses, and each runs to the next `key=`
  (#3657 tranche 17: only `name=` had, so `covenant=The Tide` was the covenant "The").
  `ship upgrade stat=<handling | armament | hull> level=<n> [ship=<ship>]` (the hull is
  the building's fortification and keeps its ceiling), `ship repair [ship=<ship>]`,
  `ship status [ship=<ship>]`. A ship reads as its area name, `Sloop 'Wavecutter'`
  (`ShipDetails.__str__`; it had read "Sloop (building 12)" on the status line and in
  the project descriptions). The quay, the deck, both upgrades, the repair gate and the
  refusals are typed in `integration_tests/test_keeping_what_is_yours_journeys.py`
  (`CommissioningAShip`; the hand-built `tests/test_ship_command.py` is gone).
- **`domains.py`**: `CmdDomain` (`domain`, #2239) — the in-play domain-management
  namespace. One `ArxCommand` routes a leading subverb to the four Actions in
  `actions/definitions/domains.py` via `action.run()` (mirrors `CmdCovenant`):
  `domain holding <domain> kind=<kind> [name=…]` → `AddDomainHoldingAction`;
  `domain improve <domain> cost=<n> [gross=<n>] [prosperity=<n>] [holding=<id>]` →
  `StartDomainImprovementAction`; `domain appoint <domain> to <char> [title=…]
  [check=<trait>]` → `AppointDomainOfficeAction`; `domain vacate <domain>` →
  `VacateDomainOfficeAction`. Bare `domain`/`domain list` lists the domains the
  caller's active persona may run; `domain offices <domain>` lists the house's
  offices + holders; `domain transfer <source> to <destination> amount=<n>` and
  `domain stature <domain>` complete the set. The `<domain>` argument is resolved by name among the
  caller's administrable domains (omit it when they run exactly one).
  A `key=` value may hold spaces; it runs to the next `key=` word. No business logic in the command; authorization is re-checked in
  the Action layer. The appointee resolves through the shared input lookup and
  `domain offices` names the house by `.name` (#3657 tranche 15: the loud search had said
  Evennia's bare line first, and `str(org)` reads "House Westrock (Society 2)"). Every
  subverb, as the leader, the steward and an outsider, is typed in
  `integration_tests/test_granting_and_staging_journeys.py` (`RunningADomain`; the hand-built
  `tests/test_domain_command.py` is gone). Its usage line keeps spaces around its separators
  ("[list | offices | holding | ...]"): a bare `|h`, `|i` or `|s` is an Evennia colour code,
  and the old "[list|offices|holding|improve|...|stature]" reached telnet as
  "[list|officesoldingmprove|appoint|vacate|transfertature]". `domain holding` passes no
  site, so a LAND or BUILDING holding kind cannot be placed from telnet (recorded open on
  #3657).
- **`pacts.py`**: `CmdPact` (`pact`, #2999) — the org-diplomacy + betrothal namespace.
  One `ArxCommand` routes a leading subverb (`list` / `propose <my-org> to <their-org>
  kind=<pact kind>` / `ratify <id>` / `dissolve <id>` / `betroth a=<kin> b=<kin>
  senior=<org> junior=<org>` / `breakvow <id> house=<org>` / `renounce <being>` / `divorce <union>`)
  as forms over one thin action each (#5350), reaching
  `world.societies.houses.pact_services` (leadership authorization re-checked there).
  The WEDDING ceremony (`ceremony` command, WEDDING type) solemnizes an active
  betrothal — no separate wedding verb. No business logic in the command.
- **`defenses.py`**: `CmdDefense` (`defense`, #2177) — the exit/room defense
  (bars/ward/alarm) namespace. One `DispatchCommand` routes a leading subverb
  (`defense install <bars|ward|alarm> [level=<n>]` / `defense upgrade
  <bars|ward|alarm> level=<n>` / `defense fund amount=<n>`) to a REGISTRY
  `ActionRef` and dispatches through `dispatch_player_action` — the same seam the
  web `DefenseInstallViewSet` uses — reaching `StartDefenseInstallationAction` /
  `FundRoomWardAction` in `actions/definitions/room_features.py`. `install` and
  `upgrade` share one Action (distinguished by whether an active defense already
  exists at a lower level, mirrors `CmdLabStation`'s install/upgrade split);
  `bars` additionally requires `exit=<name>` (resolved via the shared input lookup in
  the caller's location), `ward` requires `resonance=<name>`. Bare `defense`
  shows a status hub (ward/alarm level, resonance reserve, lapsed flag) for the
  caller's current room, if any. Read access mirrors through
  `ExitBarsViewSet`/`RoomWardViewSet`/`RoomAlarmViewSet`
  (`world/room_features/views_defense.py`). Mirrors `CmdLabStation`'s
  subverb-routing shape. No business logic in the command.
- **`hire.py`**: `CmdHire` (`hire`, #1493) — telnet face of the NPC-service lifecycle
  actions, read through forms (#5350): bare `hire` → `HireStatusAction` (`npc_status`), `hire
  <role> [as <persona>]` → `start_npc_interaction`, `hire offer <offer>` →
  `resolve_npc_offer`, `hire end` → `end_npc_interaction`, `hire accept|decline <summons>` →
  `AcceptSummonsAction` / `DeclineSummonsAction`. A risky offer is taken with the
  `/confirm` switch (`hire/confirm offer 12`) and a summons that carries
  risk with `/confirm`. The telnet conversation is the **character's** `ndb.npc_interaction`
  (#3657 tranche 14: it had read `caller.session.ndb`, and an Evennia character has no
  `session` attribute); a web call (it sends `session` or `role_id`) never reads or writes
  that, so a second web start never meets the telnet "already speaking" line. `hire <name>`
  prefers a co-located **Functionary** (#1766) standing in the caller's room, falling back
  to a global role lookup. `as <npc>` names someone standing here (their active persona) or
  a known face by name (`contact_faces_named`); the greeting is the action's, naming the
  persona who answered, and the offers it lists come back with it. The states a line can be
  refused in are the shared "That cannot be done now." plus a reason (`NO_INTERACTION`,
  `INTERACTION_ENDED`, `ALREADY_IN_INTERACTION`). Every subverb, a real mission issued, the
  risk prompt and a directed summons are typed in
  `integration_tests/test_working_the_town_journeys.py` (`HiringAnNPC`).
- **`network.py`**: `CmdNetwork` (`network`, alias `spynet`, #2820) — the org-tasking and
  spy-network namespace, thin over the REGISTRY actions in `actions/definitions/tasking.py`:
  bare `network`/`board` (`list_org_tasks`), `issue <template> org=<org>` (`issue_org_task`,
  leadership only), `assign <task> = <agent>` (`assign_task_agent`, rolls the handler's own
  check), `accept <task>` (`accept_org_task`, a mission-backed task taken as a run), `post
  <agent>` (`post_listener`), `collect` (`collect_harvest`, in person), `sweep`
  (`detect_listeners`, consentless), `clear` (`clear_room_listeners`, room authority),
  `suppress`/`flip` (`suppress_listener`/`flip_listener`, consent-gated by the owner's
  `espionage` category, closed by default) and `plant <post> about <character>=<lie>`
  (`plant_red_herring`, the flip controller's). Each line is a form (#5350): a template,
  organization, task, agent and post are found by name or number, an unknown one is the shared
  `'<typed>' not found.` line. Every subverb, as the leader, an outsider and the room's owner, with the gate
  opened by `consent category espionage=everyone`, is typed in
  `integration_tests/test_working_the_town_journeys.py` (`RunningASpyNetwork`, #3657
  tranche 14; the hand-built `tests/test_network_command.py`, whose caller was a
  `MagicMock`, is gone). Agents are named by `persona.name` on every line and in the
  API's `agent_name`: `str(persona)` reads "Wren (Established)".
- **`study.py`**: `CmdStudy` (`study`, aliases `identify` and `sense`, #5423) - an
  `ArxCommand` that dispatches `StudyAction`, or `StudyItemAction` for `study <name>'s <item>` or
  a thing on the floor (`actions/definitions/study.py`), as a REGISTRY ref through
  `dispatch_player_action(from_telnet=True)`, so a typed study takes its scene-round turn
  (`costs_turn`) as the web's does (#5350); the possessive owner is split by the item shape;
  no consent flow (a private perception
  roll, ADR-0024). Grammar: `study <name> [for <thing>] [with <sight>]`, `/discreet`,
  `/tell`; `identify <name>[=<guess>]` is a study for identity and `sense <name>` one for mood.
  `study <name> for threat` names a fight's opponent (`opponent_id`) when one by that name is
  here, and otherwise studies the person present.
  The target resolves through the shared input lookup, so a masked character is still named by key.
  Typed in `integration_tests/test_studying_journeys.py` and
  `integration_tests/test_working_the_town_journeys.py` (`SeeingWhoIsUnderTheMask`).
- **`functionary.py`**: `CmdFunctionary` (`functionary`, #1766) — list/place/remove the class-1
  Functionaries standing in the caller's current room. Bare `functionary`/`functionary list`
  lists them (open); `functionary place <role>[=<name>]` and `functionary remove <role>` are
  staff-only: the caller's *account* must pass `check_permstring("Builder")`, the way a
  `perm()` lock reads it (#3657 tranche 13: asked of the character, Evennia's
  `check_permstring` reads the character's own permissions, so a staff account puppeting an
  ordinary character was refused). Typed through the handler in
  `integration_tests/test_keeping_a_house_journeys.py` (`KeepingAFunctionary`; the hand-built
  `tests/test_functionary_command.py`, whose caller was a `MagicMock`, is gone). Thin over
  `world.npc_services.functionaries`
  (`place_functionary`/`remove_functionary`/`functionaries_in_room`); the room the caller stands
  in is resolved via `areas.services.get_room_profile`. Functionaries also surface on `look`
  (`actions.definitions.examine_extras.gather_examine_extras` appends them for a room target,
  since they are object-less and never in `contents` — see ADR-0213).
- **`story.py`**: `CmdStory` (`story`, #1495/#1853) — GM lifecycle actions + player self-service
  under one namespace (mirrors `CmdGMTable`'s precedent of mixed permission tiers in one command).
  GM subverbs (`complete <story-id>` / `resolve <episode-id> ...` / `promote <episode-id> ...` /
  `mark <beat-id> ...`) delegate to `Action().run()` and are gated by the story's Lead GM or staff
  status in the backing action layer — unchanged from #1495. Player subverbs are self-scoped, no
  GM/staff gate: bare `story` / `story list` shows the active stories of the character
  typing it (`world.stories.services.dashboards.active_stories_for_sheet_ids`, the same
  service `MyActiveStoriesView` calls with the selected character, #5288); `story beats <episode-id>` lists one of the caller's own active
  episode's beats, flagging any staked-without-signoff treasured subject inline
  (`player_pending_treasured_signoffs`); `story signoff <beat>=<subject>`
  (`story/withdraw signoff` to withdraw)
  grants/withdraws via `grant_treasured_signoff`/`withdraw_treasured_signoff` — the same service
  functions `TreasuredSignoffViewSet` calls. No business logic in the command.
  `story protect`/`story clearance` (#2001 Task 7) are the telnet face of GM-authorable
  custody protection — thin ORM + service calls over `world.stories.services.custody_clearance`
  (there is no dedicated Action here; Task 6 built plain permission functions, not a
  permission-class-gated Action, so authorization is replicated inline to match the API's
  permission classes exactly, never looser): `story protect <story> add subject=<subject> kind=<kind>
  [beat=<beat>] [notes=<text>]` (`kind` one of `npc_fate`/`personal_jeopardy` — character by name,
  global search — `item` — id — `faction` — Organization name, falling back to Society name (a
  name matching both raises a disambiguation error asking for `org=<name>` or `society=<name>`,
  the two accepted alias kind-keys — mirrors `gemit.py`'s explicit-switch spirit) —
  `location`/`custom` — freeform label) creates a `StoryProtectedSubject`; `story protect
  <story-id> remove <protected-id>` soft-deactivates (`is_active=False`, never a hard delete —
  its `CustodyClearance` decision trail CASCADEs from it); `story protect <story-id> list` shows
  every protection (active and inactive) for the story. All three are gated on the story's Lead
  GM or staff (`world.stories.permissions.user_owns_or_leads_story`, mirroring
  `IsProtectedSubjectStoryOwnerOrStaff`). `story clearance request subject=<subject> kind=<kind>
  scope=<appear|harm|remove> [story=<id>] [message=<text>]` is the identity-based path (fans out
  to every active protection sharing that identity across stories, Task 6 review Fix 4 —
  `matching_active_protected_subjects`, skipping any already-live request and reporting it back);
  `story clearance request protected=<id> scope=... [story=<id>] [message=<text>]` is the raw-pk
  variant for a custodian-relayed id (a duplicate there is a hard error, not a skip). `story
  clearance grant|deny <id> [note=<text>]` — custodian Lead GM only, no staff bypass (staff act
  only through escalate→resolve); `story clearance escalate <id>` — requester-only; `story
  clearance resolve <id> grant|deny [note=<text>]` — staff-only; `story clearance revoke <id>` —
  custodian or staff; `story clearance list [pending]` — the caller's own requests plus requests
  against stories they own/lead, staff sees all (mirrors `CustodyClearanceViewSet.get_queryset`).
  Disclosure in every line of output follows the same rule as the API (custodian GM username,
  subject label via the shared `subject_display_label` helper, and scope only — never another
  story's title/notes). `story crossover invite <event-id> story=<id> [episode=<id>] [message=<text>]`
  (inviting GM), `story crossover accept|decline <invite-id> [episode=<id>] [note=<text>]` (invited
  story's Lead GM), `story crossover withdraw <invite-id>` (inviter), `story crossover list [pending]` (#2002) — thin over
  `world.stories.services.crossover` (the same service the web `CrossoverInviteViewSet` calls);
  authorization replicated inline (sender-only withdraw, recipient-only accept/decline) so telnet
  cannot escalate. `story clock [<by>]` (#3567) dispatches `AdvanceClockAction` (key `advance_clock`,
  `actions/definitions/gm_story.py`) - spends `n` ticks (default 1) on the acting GM's current
  scene's running beat's open `SceneClock`; gated by scene-GM standing
  (`IsSceneGMPrerequisite`), not story Lead-GM standing like the subverbs above, since it paces
  the scene, not the story. `story complete|resolve|promote|mark|clock` read their lines through
  forms (#5350): `story complete <story>`, `story resolve <episode> [notes=<notes>]`,
  `story promote <episode>=<target>`, `story mark <beat_id>=<outcome> [danger=<level>]
  [notes=<notes>]`; `story scope <story>=<scope>`, `story review-status <story>` and `story surrender <story>` are forms too. The subverbs are covered by the journeys in
  `integration_tests/test_running_a_story_journeys.py` (list, beats, mark, resolve, promote,
  complete, scope, review-status, surrender) and
  `integration_tests/test_sharing_a_story_journeys.py` (protect, clearance, crossover, clock,
  signoff), typed through the handler (#3657). The hand-built tests that called
  `CmdStory.func()` and `CmdCanonReview.func()` directly are gone (#3657 tranche 4 step 3,
  ledger `docs/testing/ledger/commands.csv`): a new story verb gets its lines in those
  journeys, not a new `test_story_*.py`.
- **`story_rooms.py`**: telnet play verbs for GM story areas / temp scene rooms (#2450, epic
  #2436 slice 3) — canvas authoring (create/dig/link/place/remove a story area's rooms) stays
  web-only (epic Decision 2); only the play-time verbs get a telnet face, mirroring the "no
  telnet for staff authoring tools" split. `CmdSceneRoom` (`storyroom open`) — GM lifecycle for
  disposable temp scene rooms: `storyroom open <name> [description=<words>]` spins one up
  (`SpinUpSceneRoomAction`), and `CmdCloseSceneRoom` (`storyroom close <room>`, a room of her own
  by name or number) closes one (`CloseSceneRoomAction`,
  returning any joined characters). `CmdJoinRoom` (`storyroom join`) — bare `storyroom join` lists the
  caller's own `StoryRoomGrant` rows (`ListStoryRoomGrantsAction`); `storyroom join <room>` dispatches
  `JoinStoryRoomAction` (a room is found by name or number only among the caller's own grants; two
  rooms with one name give the numbered list).
  `CmdLeaveRoom` (`storyroom leave`) — dispatches `LeaveStoryRoomAction`, returning the caller to the
  `return_location` their grant captured at join (fallback: `home`); typed anywhere the caller
  holds no grant it answers "That cannot be done now. You are not in a story room." (#3657: every room has a profile, so
  the service's "no invitation" line had leaked through for an ordinary room). All three are thin
  `ArxCommand`s over the four REGISTRY actions in `actions/definitions/story_builder.py`; locks
  are `cmd:all()` throughout — real authorization lives in the actions/services (the grant
  itself, or `MinimumGMLevelPrerequisite` for the GM-lifecycle pair), the same seam
  `setstage.py` uses. No business logic in the command.
- **`durance.py`**: `CmdDurance` (`durance`, Progression, #1700) — the Ritual of the Durance
  readiness hub + site-convene surface. Bare `durance`/`durance status` shows level, unlock
  gate, eligible paths, declared intent, and training-site presence. `durance intent <path>`
  declares path intent (reuses `SetPathIntentAction`); `durance intent clear` clears it
  (reuses `ClearPathIntentAction`). `durance selectpath <path>` selects a path; `durance convene` calls `convene_durance_at_site` and
  echoes the session pk for the inductee to issue `ritual join <id> testament=... path=...`.
  This is setup + status only — the rite runs through `ritual` session verbs, never bypassed.
- **`progression.py`**: `CmdTraining` (`train skill`) + `CmdProgressionUnlock` (`progression`) —
  telnet faces of `ManageTrainingAction` and `PurchaseUnlockAction`. `train skill [list]` shows
  weekly AP budget and allocations; `train skill add <skill or specialization> ap=<n> [mentor=<name>]`,
  `train skill update <allocation> [ap=<n>] [mentor=<name>]` (`/nomentor` takes the mentor away), and
  `train skill remove <allocation>` dispatch through
  `dispatch_player_action` to the REGISTRY `manage_training` action. Naming a mentor only asks her
  ("You ask Hobb to teach you Villainy. Your training waits until Hobb agrees.", #5326). The mentor's side:
  `train skill requests` lists, for the whole account (a game master sees the requests addressed to an NPC she
  holds), "Asked to teach:" numbered rows ("1. Wren Alder asks Drusa Kell to teach her Villainy") and "Teaching:"
  rows; `train skill accept <n>` and `train skill decline <n>` take the number from that list and `train skill stop
  <name>[/<skill>]` names a student, each dispatching the REGISTRY `answer_mentoring` action. The command resolves
  the number or name from `mentoring_for_account`; who may answer is not decided here. `progression unlocks` lists
  class-level and thread XP-lock unlocks from the same read services the web unlock shop uses;
  `progression unlock class <unlock>` and `progression unlock thread <thread> level=<n>` dispatch to the
  REGISTRY `purchase_unlock` action; `progression unlock skill <skill>` and `progression unlock
  language <language>` buy a breakthrough. Both commands are namespaced subverb commands to avoid bare
  one-word key collisions. **Note (#2116):** `progression unlock class <unlock>` is now a real
  precondition of the Durance advance — `advance_class_level_via_session`/
  `convene_durance_at_site` additionally require the purchased `CharacterUnlock` receipt
  alongside `check_requirements_for_unlock`; see `world/progression/CLAUDE.md`'s multi-gate rule.
  **#2122:** `progression unlocks` also prepends the caller's XP balance
  (`ExperiencePointsData.current_available`) + last-5 `XPTransaction` rows, mirroring
  `CmdKudos._show_balance`'s account-scoped lookup pattern — previously the balance only
  leaked into failed-purchase error text. Not duplicated onto `sheet`. Every subverb of both
  is typed through the handler in `integration_tests/test_earning_your_keep_journeys.py`
  (`TrainingAndUnlocking`, #3657 tranche 12; the hand-built `tests/test_progression_commands.py`,
  which mocked every dispatch, is gone): a class-level unlock is bought with real XP, the
  training budget is the real shared weekly purse, and an unknown skill, mentor, allocation
  or unlock id is the action's own sentence (it used to be the ORM's "matching query does not
  exist" line).
- **`gift_learning.py`**: `CmdLearn` (`learn`, #2116) — the gift/technique/thread-weaving
  acquisition namespace. One `DispatchCommand` routes a leading subverb (`gift <id>` /
  `technique <id>` / `thread <id>`) through `dispatch_player_action` — the same seam the web
  endpoints use — reaching the three Actions in `actions/definitions/gift_acquisition.py`.
  Bare `learn`/`learn status` shows a hub: open `GiftUnlock` rows (XP cost + purchased/missing)
  and open teaching offers (pitch/cost/teacher) for both techniques and thread-weaving. Wires
  the previously-unreachable `spend_xp_on_gift_unlock`/`accept_technique_offer` services
  (`world.magic.services.gift_acquisition`) to a player-facing surface, and gives
  `accept_thread_weaving_unlock` telnet parity with its pre-existing web endpoint. No business
  logic in the command. The hub, a real XP purchase, a meter opened from a real offer and the
  refusals are typed in `integration_tests/test_earning_your_keep_journeys.py`
  (`LearningAGift`, #3657 tranche 12), together with `train technique` (`commands/training.py`: the
  meter listing, name resolution and the action's own refusals, down to the unconfigured
  "Technique Training" check named); the hand-built `tests/test_gift_learning_command.py` and
  `tests/test_training_command.py` are gone. The training session itself (the check, the
  meter fill) stays with `actions/tests/test_technique_training_action`.
- **`journals.py`**: `CmdJournal` (`journal`, #1350) — the journal authoring namespace, read
  through forms (#5350): `journal` / `journal list` → `ListJournalEntriesAction`; `journal write
  title=<text> body=<text> [about=<face>] [tags=a,b,c]` → `CreateJournalEntryAction` (add the
  `/public` switch to publish); `journal respond <entry>=praise|retort title=<text>
  body=<text>` → `RespondToJournalAction`; `journal edit <entry> [title=] [body=] [about=]`
  → `EditJournalEntryAction` (`/noabout` drops the face); `journal/reflect on=<target>
  choice=<choice> title=<text> body=<text>` → `ReflectInJournalAction`; `journal disposition
  seal|reveal` (the sheet default) → `SetJournalDispositionAction` and `journal disposition
  <entry>=seal|reveal` → `SetEntryDispositionAction`; `journal consent rivals|anyone` →
  `SetRetortConsentAction`. An entry is found by its number or title (one of her own, or one
  she may read for respond), and one that is not found is the shared "'<typed>' not found."
  Every subverb is typed through the handler in
  `integration_tests/test_earning_your_keep_journeys.py` (`KeepingAJournal`, #3657 tranche
  12), as is `goal` below (`SettingGoals`). A new journal or goal verb gets its lines there.
- **`keepsakes.py`**: `CmdKeepsake` (`keepsake`, #4530) — read through forms (#5350). Bare
  `keepsake` → `ListKeepsakesAction`; `keepsake <item> [subject=<subject>] [text=<words>]
  kind=<kind>` → `DeclareKeepsakeAction` (`/show` and `/treasured` are switches; the kind is a
  `KeepsakeSubject` choice and the subject a being, tie, deed, organization, person or place
  of that kind); `keepsake/release <item>` → `ReleaseKeepsakeAction`. An item is one she
  carries, found by number or name. The web sends `kind` and `show`.
- **`manifest.py`**: `CmdManifest` (`manifest`) — bare `manifest` → `ListManifestChoicesAction`;
  `manifest <technique>=<option>` → `ManifestSetAction`. The technique and the option are
  found by name (the option is read against the technique's own list), and the choice lines
  moved into the action module with the listing action (#5350).
- **`market.py`**: `CmdMarket` (`market`) — read through forms (#5350). Bare `market` →
  `ListMarketAction`; `market/buy <listing>`, `market/buyware <listing>`, `market/list
  <stall>=<item> price=<n>`, `market/finish <pass> [name=<text>] [description=<text>]`,
  `market/offer <recipe kind>=<fee>`, `market/commission <offer>=<item> [target=<item>]
  [name=<text>] [description=<text>] [for=<face>]` and `market/fence <item>` each run one
  action. A listing, stall, offer or item is found by number or name; one that finds nothing
  is the shared "'<typed>' not found." The web sends a finishing pass's name as `name`.
- **`missives.py`**: `CmdMissive` (`missive`, #3289): IC letters between personas. Bare
  `missive` or `missive/list` lists visible missives newest first (`* #12 From Ada - ...`, `*`
  for unread received); `missive/read|accept|refuse <id>`, `missive/send
  <name> [coin=<n>] [item=<a>, <b>] [body=<words>]` and `missive/reply <id> [coin=..] [item=..]
  [body=..]` are forms over the actions in `actions/definitions/missives.py` (#5350). The
  recipient is a listed face, never a temporary mask; a missive is found by its number among
  those the character may see.
- **`goals.py`**: `CmdGoal` (`goal`, #1350, reworked by #5381: goals have no domain and no
  weekly limit). One `ArxCommand` routes a leading subverb (`goal add title=<text> points=<n>
  [description=<text>]` / `set <goal> [title=] [points=]
  [description=]` / `drop <goal>` / `complete <goal>` / `goal/public log [goal=<goal>] title=<text>
  content=<text>` / `goal/shareable private <goal>` (`/public` and `/shareable` are optional) / `rumor <goal> [level=<1-4>]` /
  `wellknown <goal>`) to the registry Actions the web `CharacterGoalViewSet` /
  `GoalJournalViewSet` use: `SetCharacterGoalsAction`, `CompleteGoalAction` and
  `LogGoalProgressAction`. A goal is named by its number alone, as the list shows it
  (`goal set 2 points=5`; the list prints `[2] <title> - 5 pts`): goals are one list since
  the owner's ruling of 2026-12-06, which removed short term and long term. `goal log` also
  writes a journal entry about a like or a struggle: `like=<n>` or `struggle=<n>` in place
  of `goal=<goal>` (the keys being the kinds' own typed words); the action refuses a line that names a goal as well,
  and the command one that names both kinds.
  Bare `goal` lists the goals with the points used of the total, and marks a goal that is not
  private ("(Well known)", "(Rumor: Whispers)", "(Shareable)"). The three visibility verbs
  send that goal's row with the four visibility keys through `set_character_goals` and
  answer with the goal's list line; they share `visibility_kwargs` and `visibility_mark`
  with `quirks.py`. `goal record [<goal>]` lists each use of one goal (or every use on the
  character's record) and `goal note <record number>=<text>` writes the note on one use;
  both call the helpers `quirks.py` holds (`record_lines`, `write_record_note`). The verbs
  are routed through a table in `func`, and the three visibility verbs through
  `_visibility`. The usage line keeps spaces around its separators.
- **`quirks.py`**: `CmdQuirk` (`quirk`, aliases `quirks`, `like`, `likes`, `struggle`,
  `struggles`, #5381): a character's likes and struggles. The two words, their plurals,
  every line that names a kind and the command's help (`quirk_help`, set as `__doc__`) are
  built from each kind's row of names (`EntryNames` in `world/secrets/constants.py`,
  ADR-5381-I), never typed here; `goal_help` and `sheet_help` do the same for the one line
  of `goal`'s and `sheet`'s help that names them. One `ArxCommand`; the name it was
  typed under picks the kind (`self.cmdstring`), so `like add name=<text>
  [description=<text>]` writes a like and `quirk add kind=struggle name=<text>` names the
  kind in words. Subverbs: `add`, `set <n>`, `drop <n>`, `inactive <n>`, `hide <n>`,
  `active <n>`, `private <n>` (`/shareable` optional), `rumor <n> [level=<1-4>]`, `wellknown <n>`,
  `list` (hidden quirks show only with the `/all` switch). A quirk is named by its kind and its
  number in the list (`like:1`, `struggle:2`; the number alone under `like` or `struggle`),
  counted over every quirk of the kind, so a hidden one keeps its number. Every write runs
  `create_quirk`, `update_quirk` or `delete_quirk` (`actions/definitions/quirks.py`), the
  actions the web `QuirkViewSet` runs. `record [<n>]` prints the record of one quirk, or of
  every entry, through `record_lines`: each use leads with its number, then what it was
  about, the check and its result ("no roll" for a tag on a pose) and "Reverie" when one
  was spent, with the player's note under it; the 20 newest are listed and the rest
  counted. `note <record number>=<text>` runs `annotate_tagged_check` through
  `write_record_note`, the action the web's PATCH runs; text after the `=` replaces the
  note and none clears it. No business logic in the command. Typed through the handler in
  `integration_tests/test_likes_struggles_and_rumors_journeys.py` and, for `record` and
  `note`, `integration_tests/test_tagged_check_journeys.py`.
- **`progression_rewards.py`**: `CmdKudos` (`kudos`) / `CmdNominate` (`nominate`, #3738) / `CmdRandomScene` (`rscene`, alias `randomscene`) (#1348) — telnet faces of the progression-reward
  Actions. The path intent is `durance intent`.  `kudos claim
  <category> amount=<n>` dispatches `ClaimKudosAction` (a claim too small to pay any XP is
  refused before anything is written, #3657 tranche 12: it used to write and roll back, and the
  idmapper-shared balance kept the rollback out). `nominate [remove] <pose|journal|interaction>=<entry>`
  dispatches `NominateAction` / `WithdrawNominationAction`. `rscene [claim|reroll] <id>`
  dispatches `ClaimRandomSceneAction` / `RerollRandomSceneAction`. `durance intent [<path_id>|clear]`
  dispatches `SetPathIntentAction` / `ClearPathIntentAction`. All are thin REGISTRY `ArxCommand`
  subclasses; no business logic — behavior lives in `actions/definitions/progression_rewards.py`
  and `world/progression/services/`. Every one of them, and `rest` (`fatigue.py`), is typed
  through the handler in `integration_tests/test_earning_your_keep_journeys.py`
  (`ClaimingRewards`, #3657 tranche 12: a nomination off a pose Hobb really posed, a random
  scene claimed on real shared-scene evidence); the hand-built
  `tests/test_progression_rewards_commands.py` and `test_progression_rewards_e2e.py` are gone.
- **`relationships.py`**: `CmdRelationship` (`relationship`, #3957, was #1485) — the tie
  namespace. One `ArxCommand` routes a leading subverb (`declare <name>=<type> [awareness=<level>]` /
  `shift <name>=<type> to=<type> [note=<text>]` / `end <name>=<type>` /
  `reveal <name>=<type> awareness=<level>` /
  `ap <name>=<n>` / `advance <name>=<journal entry>` / `summary <name>=<text>` / `plus`/`neg
  <name>`; any subverb may also be typed as a switch, `rel/plus <name>`) and runs the matching
  tie Action via `action.run()` directly — the same seam the web
  tie panel uses (plain REGISTRY actions, not the dispatcher). Bare `relationship` / `relationship
  list` renders one line per side (labels, depth, tier); `relationship show <name|#>` adds
  gauges/AP/summary. Relationship types resolve by name (iexact); `advance` looks the named
  journal entry up among the caller's own (`author=sheet`). No consent gate (ADR-0024) — these
  describe the caller's own side of a tie, they don't compel the target's behavior. The target
  name (and `show <name>`) resolves through the shared input lookup (#3657 tranche 10: the loud
  search had said "Could not find" before the command's own error did). Every subverb, the
  switch spelling, the usages, an absent name and a bonded companion are typed through the
  handler in `integration_tests/test_keeping_ties_journeys.py` (`KeepingTies`); the
  hand-built `tests/test_relationships_command.py` is gone, and a new tie verb gets its
  lines there.
- **`covenant.py`**: `CmdCovenant` (`covenant`, #1346, #5350) — covenant membership lifecycle
  namespace, read through forms. Each sub-verb is a form that reaches its own action (the same
  actions the web dispatches; both converge on `world.covenants.services`). Grammar:
  `covenant [list]`, `covenant engage|disengage|leave|standdown [<covenant>]`,
  `covenant kick <target> [in <covenant>]`, `covenant transfer <target> [in <covenant>]`,
  `covenant rank <target>=<rank> [in <covenant>]`,
  `covenant deposit <amount> [in <covenant>]` / `covenant withdraw <amount> [in <covenant>]`
  (#2992, the covenant treasury; deposit is open to any active member, withdrawal is
  rank-gated), `covenant request-gm [<covenant>=]<message>` and
  `covenant withdraw-gm-request [in <covenant>]` (#2119). The covenant is `OwnCovenant`
  (`actions/definitions/covenant_inputs.py`): the caller's own membership, by name; left out,
  the caller's only membership is taken, and with several the line says "Choose a target
  first.". `<target>` is a member sworn under the face named (#5403), `<rank>` a rank by name
  or number; the caller's authority is read in the action ("You are not able to do that."), and
  a name that is no member is `'<name>' not found.`. `<amount>` is a whole number of 1 or more.
  Namespaced, not bare top-level keys, to avoid exit/channel/alias collisions; mirrors
  `CmdCombat`/`CmdDuel`. No business logic in the command. Covenant induction and banner-call
  rise are session-driven via `CmdRitual` + `CovenantInductionAdapter`/`BannerCallAdapter`
  (see `ritual_adapters.py`).
  Every subverb, the usages and the which-covenant prompt are typed through the handler in
  `integration_tests/test_gatherings_coffers_and_wares_journeys.py` (#3657 tranches 2 and 9;
  the hand-built `tests/test_covenant_command.py` is gone), as are `gm dashboard`, `gm claim`
  and `gm idle` (`tests/test_gm_ops_command.py` gone) and, in the staging journey, `gm suggest`
  (`tests/test_gm_ops_catalog.py` gone). A new covenant or `gm` subverb gets its lines there.
- **`events.py`**: `CmdEvent` (`event`, alias `events`, #1499, #5350) — the event lifecycle + invitee RSVP
  namespace, every verb a form of its own event action (`actions/definitions/events.py`, inputs in
  `events_inputs.py`, what each is also written as for the web in `events_wires.py`). `event create
  [name=<text>] [room=<name or number>] [when=<datetime>] [desc=<text>] [visibility=public|private]
  [phase=<dawn, day, dusk or night>]` → `CreateEventAction` (acts as the caller's active persona);
  `event schedule|start|complete|cancel <event>` → the host-lifecycle actions (account-authorized: the
  actor's own account outranks a supplied one, `acting_account`, and the web passes an account and no
  actor); `event invite <event> [persona=<face>] [org=<name>] [society=<name>] [by=<face>]` →
  `InviteToEventAction` (exactly one target; a persona invitee is told, with the two `event rsvp ... answer=`
  lines to type, #3657); `event rsvp <invitation> answer=accept|decline` → `RespondInvitationAction`
  (the invitee acts as their own active persona); `event grandeur <event> category=… amount=… [org=<name>]`
  → `ContributeGrandeurAction`; `event cater <container>` → `CaterEventAction`. Bare `event` / `event list` →
  `ListEventsAction` and `event show <event>` → `ShowEventAction`. `when=` accepts ISO 8601 or
  `YYYY-MM-DD HH:MM`; `name=`, `desc=` and `when=` may hold spaces (they run to the next clause word). No
  consent gate (ADR-0024 — events are calendaring; an invitation does not compel behavior).
- **`vault.py`**: `CmdVault` (`vault`, #2179) — the room vault's access list, a `DispatchCommand`
  over `vault_access_add`/`vault_access_remove`/`vault_access_list` (`actions/definitions/vault.py`,
  gated on TENANT-or-above standing in the room). `vault status` is a read; `vault access add
  <persona>` / `add/org <organization>` / `remove ...` / `list`. The `/org` rides the subverb token
  and `func()` splits it off (#3657: typed through the handler, `add/org` had been read as one
  unknown subverb). Replies name the persona or organization by `.name`, never `str()`. The org
  vault and treasury (`vault_deposit`, `vault_withdraw`, `treasury_withdraw`, `deliver_collection`,
  `actions/definitions/org_vault.py`) have no telnet verb; the web dispatches them.
- **`evennia_overrides/builder.py`**: `CmdDesc` (`@desc`), `CmdDig` (`@dig`), `CmdOpen` (`@open`), `CmdLink`
  (`@link`), `CmdUnlink` (`@unlink`) and the three below. `@desc` writes through
  `write_description` (#4329).
  - `CmdName` (`@name`/`@rename`) renames through `write_name`: a character through
    `rename_character` (key, primary persona name, particled-name aliases), a room through
    `set_room_display_data(bypass_ownership=True)` (key and `longname`, which `where` and the
    area path read), an item through `items.services.materialize.set_item_name`
    (`custom_name`, which the inventory reads, and the game object's key, which `look`
    reads), a companion through `companions.services.rename_companion` (`Companion.name`
    and the key), anything else by key with an existing `longname` kept in step. Aliases
    after `;` stay Evennia aliases; `*account` renames stay Evennia's.
  - `CmdSetHome` (`@sethome`) on a character calls `set_primary_home` for the character's
    active persona, so Evennia's `home`, `CharacterSheet.current_residence` and the tenancy's
    `is_primary_home` agree; it refuses a room the persona has no tenancy standing in, so
    staff grant the tenancy first. Any other object keeps Evennia's `home`.
  - `CmdSetAttribute` (`@set`) sends `<obj>/desc` on a game object (view, set, clear and
    `/edit`) to `read_description`/`write_description`; `set <obj>/desc = <text>` skips
    Evennia's Python-literal parsing, so prose is stored as typed, and `desc` among several
    attributes (`set rock/desc/weight = ...`) is refused rather than parsed. Every other
    attribute, and any account, script or channel, is stock.
  - `@spawn` and `@copy` are removed: they made objects without the `ObjectDisplayData` and
    `RoomProfile` Arx reads, and nobody uses them. `@wipe`, `@cpattr` and `@mvattr` remain
    stock and still act on Evennia's retired `desc` Attribute, not on the description `look`
    shows; nobody ruled on them.
  Every one of these, the line editor included, is typed through the handler by a staff
  character in `integration_tests/test_keeping_a_house_journeys.py` (`DescribingTheHouse`,
  #3657 tranche 13); the hand-built `tests/test_desc_command.py` and

### Account Commands (`account/`)
Every command here is an `AccountFormCommand` (`account/base.py`): forms for parsing and help,
and a thin account-authorized action (`actions/definitions/account_commands.py`,
`sheet_commands.py`) that runs with `actor=None` and the account passed by the command. They are
typed in `integration_tests/test_account_commands_journeys.py`; the hand-built
`account/tests/test_staff_contact.py` and `test_prompt_reply.py` are gone, and `test_reboot.py`
keeps only the lock and cmdset checks. `prompt reply` is `prompt reply key=<prompt>
answer=<answer>`. `sheet`'s overview and sections run in `SheetView` (`account/sheet.py`), which
`SheetAction` builds; `sheet/<section>` is one form per switch, so an unknown section shows the
generated usage lines.
- **`account_info.py`**: `CmdAccount` (`@account`/`account`) — bare shows account information
  display; `account email <address>` (#2122) sets/updates the account's primary allauth
  `EmailAddress` and (re)sends the confirmation email — the telnet path to satisfy
  `can_apply_for_characters()`'s verified-email gate for `create <user> <pass>`-registered
  accounts, which collect no email otherwise. Operates on `self.account` only (no
  target-account argument — can't touch another account's email). Calls
  `EmailAddress.set_as_primary()` + `EmailAddress.send_confirmation(request=None,
  signup=False)` directly rather than the higher-level `EmailAddress.objects.add_email()` /
  `send_verification_email_to_address()` helper — that helper additionally calls
  `django.contrib.messages.add_message(request, ...)`, which requires a real `HttpRequest`
  with message-storage middleware and raises `TypeError` on `request=None` outside an HTTP
  request/response cycle (this project has `django.contrib.messages` installed via Evennia's
  default settings). `send_confirmation(request=None, ...)` is itself a documented allauth
  call shape (confirmations sent outside a request context) and is safe here because
  `settings.FRONTEND_URL` / `HEADLESS_FRONTEND_URLS` is always an absolute URL, so allauth's
  `render_url` never dereferences `request.build_absolute_uri`. `can_apply_for_characters()`
  (`evennia_extensions/models.py`) is unchanged — this command only gives telnet-only accounts
  a path to satisfy it. Also home to `CmdRoster` (`roster`/`roster status`, #2122) — read-only
  status of the caller's own pending `RosterApplication` rows via `PlayerData
  .get_pending_applications()`; roster browsing stays web-only (by design), scoped to the
  caller's own `PlayerData` (no id-based lookup exists, so it can't leak another account's
  applications). Both are typed from the puppet in
  `integration_tests/test_earning_your_keep_journeys.py` (`MindingTheAccount`, #3657 tranche
  12; the hand-built `tests/test_account_info_command.py` is gone), which is how the alias
  collision noted under `evennia_overrides/system.py` came to light. An account command
  reached through a character answers the account (`self.caller.msg` goes to the account's
  sessions, the same screen on telnet).
- **`character_switching.py`**: `CmdIC` (`@ic <character>`, the whole name or the start of one) and
  `CmdCharacters` — character switching, both over `PuppetCharacterAction` and `CharacterListAction`
- **`reboot.py`**: `CmdReboot` (`@reboot`, `perm(reboot) or perm(Developer)`, #4001) — stop
  and restart BOTH Evennia daemons from inside the game. Thin over
  `evennia_extensions.reboot.request_reboot`: announce, write
  `<GAME_DIR>/server/reboot.requested`, then `SESSION_HANDLER.portal_shutdown()` exactly as
  `@shutdown` does; the root watchdog (`arxii-watchdog.sh.j2`, once a minute) starts the
  inactive unit when it finds a fresh request file. Deliberately its own verb: Evennia's
  `@shutdown` stays a real shutdown (a staffer taking the game down to work on it must not
  get it back by surprise, maintainer ruling 2026-09-24), and Evennia's `@restart` is an
  alias of `@reload` (Server only), which is why this is not called `@restart`. The staff
  console's "Restart game" control sends this line after an inline confirm. Not an Action:
  it is a system command beside the inherited `@reload`/`@reset`/`@shutdown`, with no game
  state to dispatch.
- **`sheet_sections.py`**: the `sheet/<section>` renderers + `SHEET_SECTIONS` registry. Sections:
  `known` (`sheet/known [character]`, #5381 — the likes, struggles and goals a character is
  known for, read through `character_sheets.serializers.known_for`, the web sheet's own
  list: well known entries, and a rumor only when the viewing character has learned its
  secret, and nothing at all while the character presents a mask the viewer has not seen
  through or a named alternate identity (`known_for`'s required `identity_revealed`,
  answered by `identity_revealed_to_viewer`, the rule `look` reads); a player's own
  entries, private ones included, are on bare `sheet`, printed by
  `quirks.quirk_list_lines` and `goals.goal_list_lines`, the renderers `quirk` and `goal`
  use; typed in `integration_tests/test_likes_struggles_and_rumors_journeys.py`);
  `secret` (`sheet/secret [character]`, #1334 — your own secrets, or the ones you know about a
  character; locked layers "Unknown"); `renown` (`sheet/renown`, #676 — your prestige / fame tier /
  society standing, via `build_renown_payload`, mirroring the web `RenownPanel`); `relationship`
  (`sheet/relationship`, — your regard toward others, a qualitative warm/cold/neutral read of
  `CharacterRelationship.affection`, mirroring the web `RelationshipsSection`); `standing`
  (`sheet/standing` — your **organizational** positions: org memberships with rank titles + org
  reputations, scoped to active persona; distinct from `renown`, which holds fame / prestige /
  *society* reputation); `covenant` (`sheet/covenant` — your covenant membership(s), role, rank,
  and which you're *engaged* in, from `CharacterCovenantRole`; read-only); `title`
  (`sheet/titles`, #1522 — the earned, displayable titles your PRIMARY persona holds, from
  `achievements.PersonaTitle` (retargeted from `CharacterSheet` onto `Persona`, #3466, ADR-0253
  — a title names the face that earned it, so a deed earned behind a mask titles the mask and
  never surfaces here); cosmetic, mirrors the web Titles tab); `distinction`
  (`sheet/distinction`, #1446 — your distinctions, secret-badged, over the shared
  `_build_distinctions` builder, mirroring the web Distinctions tab); `magic` (`sheet/magic`,
  #1446 — gifts/techniques/motif/aura/**resonance balances** (#2032) over the shared
  `_build_magic` builder, mirroring the web Magic tab; describe-only — casting/weaving/rituals
  stay in-scene, per "the sheet describes; the scene does" in `design-tenets.md`; resonance
  *history* is a separate read surface, `resonance history` (`commands/resonance.py`));
  `status` (`sheet/status`, #1446 — condition, fatigue, and
  anima as qualitative words (wound band, fatigue zones, `anima_band_for`), plus coin
  (`format_coppers`) and weekly AP (current/effective-maximum/banked); self-only, read-only,
  mirroring the web Status tab). Each is thin over its app's data. Add a section: a renderer
  + a registry entry (+ `SECTION_NAMES`). Standing and covenant now also have web homes: standing
  lives in the consolidated **Reputation** tab (society + org standing + covenant associations);
  covenant core identity surfaces in the sheet header, with full detail in the Reputation tab's
  covenant subsection (#1446). Status and Inventory now also have web homes: the game-rail
  **Status** and **Inventory** tabs (`frontend/src/status/`,
  `frontend/src/inventory/components/InventorySidebarPanel.tsx` — the latter reuses
  `useInventory`/`useEquippedItems`/`ItemCard` with Worn badges + a `/wardrobe` link).

### Social Commands (`social/`)
- **`blocking.py`**: `CmdBlock`/`CmdUnblock`/`CmdShareBlock`/`CmdMute`/`CmdUnmute`/`CmdBlockList`
  (#1278) — telnet face of the block/mute controls; thin over `world.scenes.block_services`/
  `mute_services`. **Account-first by default (#2996):** `block`/`mute` cover the target's
  whole account unless the caller passes the `/persona` switch, which opts into the narrower
  advanced shape (only the exact face named) — see `world/scenes/CLAUDE.md`'s Block/Mute
  entries and ADR-0204.
- **`tidings.py`**: `CmdTidings` (`tidings`, #1450) — the pull/browse face of the public-reaction
  tidings feed; thin over `world.tidings.services.public_feed_for` (the same service the web
  `/api/tidings/feed/` endpoint calls). Lists recent deeds + scandals the active character's
  societies are aware of, newest first. (`gossip`/`news` are intentionally *not* used — `gossip`
  is reserved for level-1-secret access at hubs, `news` for OOC game news; criers are NPCs.)
  Both scopes, the mask and the established face are typed through the handler in
  `integration_tests/test_earning_your_keep_journeys.py` (`CatchingUpOnTidings`, #3657 tranche
  12; the hand-built `tests/test_tidings_command.py` is gone).
- **`evidence.py` (social/)** (#1825): `CmdEvidence` (`evidence <subverb>`) — the
  physical-evidence namespace: bare `evidence` lists at-scene leavings of your own
  deeds + held evidence; `gather [<id>]` / `dispose <id>` / `examine <id>` dispatch the
  matching evidence Actions by plain-int id; `produce <#>` indexes your known
  frame-anchored accusations and dispatches `ProduceCaseEvidenceAction`
  (authority-gated in the service). No business logic in the command.
- **`accusations.py` (social/)** additions (#1825): `CmdAccuse` gains `/refute [<#>]`
  (list + dispatch `RefuteAccusationAction` — the consentless defense) and
  `/denounce [<#>]` (list proven-fabrication authorship facts + dispatch
  `DenounceFramerAction` — the consent-gated backfire). `CmdFrame` (`frame <char> =
  <crime-kind> : <the claim>`) opens a frame-job project from your held gathered
  evidence at a Workshop of Iniquity; bare `frame` lists what you hold. The mint, the
  consent refusal, `accuse/crime` against a real crime kind, and the refute and
  denounce lists are typed against a target who opens and closes the All Antagonism group
  in `integration_tests/test_minding_your_own_affairs_journeys.py`
  (`ManufacturingAScandal`, #3657 tranche 18; the hand-built
  `tests/test_accuse_command.py`, four parse checks, is gone). The accusation actions
  name the target by `persona.name` (they had read "Hobb (Primary)").
- **`gossip.py`**: `CmdGossip` (`gossip`, #1572) — work the rumor mill at a **social hub**. Thin over
  `world.secrets.gossip`: `gossip` (list your gossipable Level-1 secrets + their heat here), `gossip
  seek` (roll to overhear a hot secret you don't know), `gossip plant <#>` (spread it — raises
  regional heat), `gossip suppress <#>` (lower heat), `gossip smear <char> = <claim>`
  (#1825 — dispatch `SmearAction`: the one-move L1 accusation through the rumor mill). Gated on Gossip ≥ 1 + standing in an
  `is_social_hub` room (the services enforce both; the command surfaces the skill gate). The reserved
  `gossip` verb the tidings note above set aside.
- **`entrance_flourish.py`** (#1140/#2183): `CmdEnter` (`entry [<technique>[=<target>]]`) — a
  thin `ArxCommand` (`action = EntranceAction()`) that dispatches through `action.run()`.
  Bare `entry` runs the pre-existing ActionTemplate social-check path unchanged; with a
  `<technique>` argument (resolved among the caller's own known techniques by name), it
  resolves an optional `<target>` persona in the room's active scene and dispatches the
  **technique-driven entrance** path (`_execute_technique_entrance` — see
  `src/actions/CLAUDE.md` and `world/magic/CLAUDE.md` "Technique Entrance") instead — the
  technique cast IS the entrance's check. `CmdFlourish` (`entry flourish <resonance>`) — thin
  wrapper resolving a pending entry-flourish offer via `ResolveFlourishOfferAction`.
- **`drift_correction.py`** (#4733, #5123, #5124, #5350): `CmdAura` (`aura`). Bare `aura` runs `ShowAuraAction`: the aura in words (each affinity's share as "nearly all", "a tenth";
  never a number), the unsettled line ("Your Ruin has grown strong enough to make you
  unsettled." from `drift_for` / `unsettled_line`), then the
  waiting reflections (each as "<title> (<writing>). <what the rite will do>"), the offerings
  carried that count, the deeds not yet reflected on (by number, as `reflect` lists them) and the
  open chance to atone ("A chance to atone is open: up to 3 toward Fury."), or "You have no
  reflections waiting.", or the rite-not-ready sentence. `aura settle <offering>` runs
  `PerformSettlingRiteAction`; the offering is a `Carried` input (a name starts the item's name, a worn
  piece counts) checked by `CountsAsOffering` for what is waiting, and the REST view still sends
  `components_provided`. A name that finds nothing is the shared not-found line, several the numbered
  list. Nothing else settles. Thin: rules live in
  `world/magic/services/drift_correction.py` and `world/magic/services/settling_preview.py`.

### Magic-Adjacent Commands (`commands/`)
- **`dramatic_moments.py`** (#2183, #2227, #5350): `CmdMoment` (`moment`) — the GM-facing
  Dramatic Moment Suggestion inbox surfaced by technique entrances, all on forms.
  `moment suggestions` (`ListMomentSuggestionsAction`) lists PENDING suggestions for the active
  scene here; `moment confirm <id>` / `moment dismiss <id>` resolve one
  (`ConfirmDramaticMomentSuggestionAction` / `DismissDramaticMomentSuggestionAction`,
  `actions/definitions/dramatic_moments.py`, the same seam the web `GMPromptViewSet` (#4101)
  uses). The actor's own account authorizes (`acting_account`, `actions/kwarg_parsing.py`); the
  `account` kwarg is for the web view and tests that run an action with no character.
  GM-gated (scene GM, owner, or staff) entirely in the Actions. `moment tag <character>=<type>
  [resonance=<name>]` (`TagDramaticMomentAction`, #2227) is the direct-tagging telnet parity for
  the web `DramaticMomentTagDialog`: the character is found as a GM tool finds a real name, the
  type and the resonance by name, and the action calls `create_dramatic_moment_tag`.
  `moment tag list` (`ListDramaticMomentTypesAction`) browses the authored `DramaticMomentType`
  catalog; a type with no resonance lists as "their own resonance", since its grant follows the
  character's own (#4323). Both GM-gated via `_account_can_gm_scene` on the actor's active scene
  (#5327 narrows what a tag may do: only the scene's GM and staff name a resonance the
  character does not already have, nobody tags a character she plays, a character who is not
  part of the scene is refused ("That character is not part of this scene."), and a worn payer
  refuses the tag before it is written; the service decides all of it, so `moment confirm` for
  the GM's own character is refused with the same line). A name that is not found, an unknown
  type and an unknown resonance are the shared "'<typed>' not found." line.

### Commands with no description above
Each entry gives the key, any alias, a lock other than `cmd:all()`, and the lines the forms read
(the same ones help prints). Behaviour is in the class docstring.

- **`social/friends.py`**: `CmdFriends` (`+friends`, also `friends`)
- **`social/friends.py`**: `CmdUnfriend` (`+unfriend`, also `unfriend`):
  - `+unfriend <friend>`
- **`evennia_overrides/system.py`**: `CmdAccounts` (`@accounts`), lock `cmd:perm(listaccounts) or perm(Admin)`
- **`organizations.py`**: `CmdAppeal` (`appeal`):
  - `appeal <organization> title=<title> body=<body>`
  - `appeal list <organization>`
  - `appeal signon <appeal> [note=<note>]`
  - `appeal resolve <appeal> [answer=<answer>] verdict=<grant|decline>`
  - `appeal withdraw <appeal>`
- **`set_off.py`**: `CmdSetOff` (`apply`): `apply <capability> to <object>`, built at run time without forms
- **`assets.py`**: `CmdIntroduce` (`asset introduce`):
  - `asset introduce <asset>=<ally>`
- **`social/blocking.py`**: `CmdUnblock` (`block lift`):
  - `block lift <blocked>`
- **`social/blocking.py`**: `CmdBlockList` (`block list`)
- **`social/blocking.py`**: `CmdShareBlock` (`block share`):
  - `block share <blocked>`
- **`boards.py`**: `CmdBoardPost` (`board post`):
  - `board post <title> body=<body>`
- **`conditions.py`**: `CmdBreakFree` (`breakfree`):
  - `breakfree <condition>`
- **`conditions.py`**: `CmdBreathe` (`breathe`)
- **`canon_review.py`**: `CmdCanonReview` (`canon`), lock `cmd:perm(Admin)`:
  - `canon list`
  - `canon clear <review> [notes=<notes>]`
  - `canon changes <review> notes=<notes>`
- **`carry.py`**: `CmdCarry` (`carry`):
  - `carry <target>`
- **`carry.py`**: `CmdSetDown` (`carry release`)
- **`gift_substance.py`**: `CmdConjure` (`conjure`):
  - `conjure[/confirm] <gift>`
- **`consider.py`**: `CmdConsider` (`consider`, also `assess`):
  - `consider <opponent>`
- **`crown.py`**: `CmdCrown` (`crown`):
  - `crown bid <organization>`
  - `crown vote <for|against>`
- **`consent.py`**: `CmdDeceive` (`deceive`):
  - `deceive <target> [aim=<aim>] [invoke=<invoke>] [line=<line>] [pull=<pull>] [burn=<burn>] [tier=<number>]`
- **`doorman.py`**: `CmdDoorman` (`doorman`, also `doormen`):
  - `doorman list`
  - `doorman status`
  - `doorman assign <npc>`
  - `doorman unassign`
- **`expulsion.py`**: `CmdExpel` (`expel`):
  - `expel lift <bar>`
  - `expel <target>`
- **`primum.py`**: `CmdExtract` (`extract`):
  - `extract <substance> from <opponent>`
  - `extract <substance>`
- **`mood.py`**: `CmdFeel` (`feel`):
  - `feel clear`
  - `feel <mood>`
  - `feel <mood> because <reason>`
  - `feel <mood> depth <depth> because <reason>`
- **`consent.py`**: `CmdFlirt` (`flirt`):
  - `flirt <target> [aim=<aim>] [invoke=<invoke>] [line=<line>] [pull=<pull>] [burn=<burn>] [tier=<number>]`
- **`evennia_overrides/perception.py`**: `CmdGlance` (`glance`):
  - `glance <target>`
- **`species_gm.py`**: `CmdMakeShade` (`gm shade`):
  - `gm shade <target>`
- **`technique.py`**: `CmdTechnique` (`gm technique`), lock `cmd:perm(Builder)`:
  - `gm technique draft <name>`
  - `gm technique show`
  - `gm technique set [name=<name>] [description=<description>] [gift=<gift>] [effect=<effect>] [category=<category>] [tier=<tier>] [intensity=<intensity>] [control=<control>] [anima=<anima>] [pool=<pool>]`
  - `gm technique restrict add <restriction>`
  - `gm technique restrict remove <restriction>`
  - `gm technique grant add capability=<capability> [base=<base>] [mult=<mult>]`
  - `gm technique grant remove <row>`
  - `gm technique damage add type=<type> size=<size>`
  - `gm technique damage remove <row>`
  - `gm technique condition add template=<template> [severity=<severity>] [duration=<duration>]`
  - `gm technique condition remove <row>`
  - `gm technique dispel add template=<template> [target=<target>] [minsl=<minsl>] [allstacks=<allstacks>]`
  - `gm technique dispel remove <row>`
  - `gm technique price`
  - `gm technique author`
  - `gm technique discard`
- **`guard.py`**: `CmdGuard` (`guard`, also `guards`):
  - `guard list`
  - `guard status`
  - `guard assign <npc>`
  - `guard unassign`
- **`agriculture.py`**: `CmdHarvest` (`harvest`)
- **`hazard.py`**: `CmdEndure` (`hazard endure`)
- **`hazard.py`**: `CmdRetreat` (`hazard retreat`)
- **`evennia_overrides/help.py`**: `CmdHelp` (`help`, also `?`)
- **`social/blocking.py`**: `CmdUnmute` (`mute lift`):
  - `mute lift <muted>`
- **`conditions.py`**: `CmdNudge` (`nudge`):
  - `nudge accept <nudge>`
  - `nudge accept`
  - `nudge decline <nudge>`
  - `nudge decline`
- **`consent.py`**: `CmdPerform` (`perform`):
  - `perform <target> [aim=<aim>] [invoke=<invoke>] [line=<line>] [pull=<pull>] [burn=<burn>] [tier=<number>]`
- **`consent.py`**: `CmdPersuade` (`persuade`):
  - `persuade <target> [aim=<aim>] [invoke=<invoke>] [line=<line>] [pull=<pull>] [burn=<burn>] [tier=<number>]`
- **`evennia_overrides/items.py`**: `CmdPut` (`put`):
  - `put <target> in <container>`
- **`speaker_queue.py`**: `CmdLine` (`queue`):
  - `queue status`
  - `queue open`
  - `queue close`
  - `queue join`
  - `queue leave`
  - `queue next`
  - `queue skip <speaker>`
- **`retire.py`**: `CmdRetire` (`retire`):
  - `retire <target>`
- **`select.py`**: `CmdSelect` (`select`):
  - `select <option>`
- **`servant.py`**: `CmdServant` (`servant`, also `servants`):
  - `servant list`
  - `servant status`
  - `servant assign <npc>`
  - `servant unassign`
  - `servant meal`
  - `servant bath`
- **`evennia_overrides/help.py`**: `CmdSetHelp` (`sethelp`), lock `cmd:is_staff()`
- **`dreams.py`**: `CmdSleep` (`sleep`)
- **`stealth.py`**: `CmdSneak` (`sneak`):
  - `sneak reveal <target>`
- **`traps.py`**: `CmdDisarm` (`trap disarm`):
  - `trap disarm <trap>`
- **`conditions.py`**: `CmdTreatCondition` (`treat`):
  - `treat <target> [=<candidate>]`
- **`evennia_overrides/communication.py`**: `CmdTabletalk` (`tt`, also `tabletalk`):
  - `tt <text>`
- **`turf.py`**: `CmdTurf` (`turf`):
  - `turf push <crew>`
- **`evennia_overrides/builder.py`**: `CmdUnlink` (`unlink`), lock `cmd:perm(unlink) or perm(Builder)`
- **`stealth.py`**: `CmdUnsneak` (`unsneak`)
- **`voyages.py`**: `CmdVoyage` (`voyage`, also `voyages`):
  - `voyage method <method>`
  - `voyage invite <target>`
  - `voyage accept <invite>`
  - `voyage decline <invite>`
  - `voyage depart`
  - `voyage advance`
  - `voyage arrive`
  - `voyage stop`
  - `voyage status`
  - `voyage <destination>`
- **`wake.py`**: `CmdWake` (`wake`)
- **`conditions.py`**: `CmdWounds` (`wounds`):
  - `wounds <target>`
- **`account/character_switching.py`**: `CmdCharacters` (`@characters`, also `characters`, `chars`)
- **`seance.py`**: `CmdSeance` (`accept seance`, also `decline seance`):
  - `accept seance` lists the offers
  - `accept seance <id>`
  - `decline seance <id>`
- **`wedding.py`**: `CmdWedding` (`accept wedding`, also `decline wedding`):
  - `accept wedding` lists the offers
  - `accept wedding <id>`
  - `decline wedding <id>`
- **`evennia_overrides/communication.py`**: `CmdPage` (`page`), described with `CmdSay` above
- **`channels.py`**: `CmdChannel` (`channel`, also `chan`, `channels`):
  - `channel list`, `channel join <name>`, `channel leave <name>`, `channel mute <name>`, `channel unmute <name>`
  - `channel as <name>` lists who you can speak as, and `channel as <name>=<number>` picks one
  - `channel <name>=<message>`
- **`account/staff_contact.py`**: `CmdPetition` (`petition`):
  - `petition status`

### Lines left out of a description above

- **`social/accusations.py`**: `CmdAccuse` (`accuse`):
  - `accuse refute`
  - `accuse refute <secret>`
  - `accuse denounce`
  - `accuse denounce <secret>`
- **`battle.py`**: `CmdBattle` (`battle`):
  - `battle join <place>`
  - `battle encounters`
  - `battle round`
  - `battle resolve`
  - `battle conclude`
  - `battle encounter open <place>`
- **`boards.py`**: `CmdBoard` (`board`):
  - `board read <post>`
  - `board remove <post>`
- **`ceremonies.py`**: `CmdCeremony` (`ceremony`, also `ceremonies`):
  - `ceremony show`
  - `ceremony blessing <honorees> [=<being>]`
  - `ceremony blessing [=<being>]`
  - `ceremony sermon <honorees> [=<being>]`
  - `ceremony sermon [=<being>]`
  - `ceremony wedding <honorees> [=<being>]`
  - `ceremony wedding [=<being>]`
  - `ceremony coronation <honorees>=<title>`
  - `ceremony rite <rite>[,<honorees>] [=<being>]`
  - `ceremony speech <speaker> [=<honoree>]`
  - `ceremony abandon`
- **`combat_maneuvers.py`**: `CmdCombat` (`combat`):
  - `combat combos`
  - `combat cover <ally>`
  - `combat[/soulfray] interpose <ally> [with <technique>] [into <destination>]`
  - `combat[/soulfray] interpose [with <technique>] [into <destination>]`
  - `combat succor <ally>`
  - `combat use <item> [on <who>]`
  - `combat demoralize <opponent>`
  - `combat taunt <who>`
  - `combat parley <opponent>`
  - `combat mark <opponent>`
  - `combat dodge`
  - `combat dodge <place>`
  - `combat dodgewith <technique> [tier=<number>] [autopull=<off>]`
  - `combat dodgedefault <technique> [tier=<number>] [autopull=<off>]`
  - `combat autopull <off> [tier=<number>]`
  - `combat autopull <tier> [autopull=<off>]`
  - `combat charge <opponent> with <technique>`
  - `combat[/thrown][/soulfray] strike <opponent> [with <weapon>] [using <technique>]`
  - `combat strike <thing> [with <weapon>]`
  - `combat joust with <technique>`
  - `combat joust <technique>`
  - `combat[/soulfray] await <technique>`
  - `combat engage <opponent>`
  - `combat disengage`
  - `combat join`
  - `combat leave`
  - `combat ready`
  - `combat combo <combo>`
  - `combat revert`
  - `combat yield`
- **`consent_preferences.py`**: `CmdConsent` (`consent`):
  - `consent off`
- **`covenant.py`**: `CmdCovenant` (`covenant`):
  - `covenant list`
  - `covenant disengage`
  - `covenant disengage <covenant>`
  - `covenant leave`
  - `covenant leave <covenant>`
  - `covenant standdown`
  - `covenant standdown <covenant>`
- **`duels.py`**: `CmdDuel` (`duel`):
  - `duel decline <challenge>`
  - `duel decline`
  - `duel withdraw <challenge>`
  - `duel withdraw`
  - `duel risk`
- **`encounter.py`**: `CmdEncounter` (`encounter`):
  - `encounter start <timed|ready|manual>`
  - `encounter begin`
  - `encounter resolve`
  - `encounter spawn <template> [at <position>] [level=<number>]`
  - `encounter default <swarm|mook|elite|boss|hero_killer>`
  - `encounter addpc <character>`
  - `encounter removepc <participant>`
  - `encounter removenpc <opponent>`
  - `encounter pause`
  - `encounter end`
  - `encounter stakes <local|regional|national|continental|world>`
  - `encounter risk <low|moderate|high|extreme|lethal>`
  - `encounter pace <timed|ready|manual>`
  - `encounter timer <timer>`
  - `encounter curve <curve>`
- **`endorse.py`**: `CmdEndorse` (`endorse`):
  - `endorse decline <face> [pose=<number>]`
- **`events.py`**: `CmdEvent` (`event`, also `events`):
  - `event start <event>`
  - `event complete <event>`
  - `event cancel <event>`
- **`social/evidence.py`**: `CmdEvidence` (`evidence`):
  - `evidence list`
  - `evidence gather`
  - `evidence gather <evidence>`
  - `evidence dispose <evidence>`
  - `evidence produce`
  - `evidence produce <case>`
  - `evidence examine <evidence>`
- **`gemit.py`**: `CmdGemit` (`gemit`), lock `cmd:perm(Admin)`:
  - `gemit organization <organizations>=<message>`
- **`gm_tables.py`**: `CmdGMTable` (`gm table`):
  - `gm table list`
- **`goals.py`**: `CmdGoal` (`goal`):
  - `goal list`
  - `goal drop <goal>`
  - `goal complete <goal>`
  - `goal[/shareable] private <goal>`
  - `goal rumor <goal> [level=<number>]`
  - `goal wellknown <goal>`
- **`social/gossip.py`**: `CmdGossip` (`gossip`):
  - `gossip list`
- **`hire.py`**: `CmdHire` (`hire`):
  - `hire decline <summons>`
- **`progression_rewards.py`**: `CmdKudos` (`kudos`):
  - `kudos balance`
  - `kudos death <target>`
- **`gift_learning.py`**: `CmdLearn` (`learn`):
  - `learn gift <gift>`
  - `learn technique <offer>`
  - `learn thread <offer>`
- **`quirks.py`**: `CmdLike` (`like`, also `likes`):
  - `like[/all] list`
  - `like set <quirk> [name=<name>] [description=<description>]`
  - `like drop <quirk>`
  - `like inactive <quirk>`
  - `like hide <quirk>`
  - `like active <quirk>`
  - `like[/shareable] private <quirk>`
  - `like rumor <quirk> [level=<number>]`
  - `like wellknown <quirk>`
  - `like record`
  - `like record <quirk>`
  - `like note <record>=<note>`
- **`missives.py`**: `CmdMissive` (`missive`):
  - `missive accept <missive>`
  - `missive refuse <missive>`
- **`motif.py`**: `CmdMotif` (`motif`):
  - `motif list`
- **`network.py`**: `CmdNetwork` (`network`, also `spynet`):
  - `network board`
  - `network issue <template> org=<organization>`
  - `network assign <task>=<agent>`
  - `network accept <task>`
  - `network post <agent>`
  - `network collect`
  - `network sweep`
  - `network clear`
  - `network suppress`
  - `network flip`
  - `network plant <post> about <subject>=<content>`
- **`progression_rewards.py`**: `CmdNominate` (`nominate`):
  - `nominate list`
  - `nominate remove <pose|journal|interaction>=<entry>`
- **`organizations.py`**: `CmdOrg` (`org`):
  - `org invite <target> in <organization>`
  - `org apply <organization>`
  - `org join <organization>`
  - `org leave <organization>`
  - `org promote <target> in <organization>`
  - `org demote <target> in <organization>`
  - `org expel <target> in <organization>`
  - `org favor <target> in <organization>=<citation>`
  - `org disfavor <target> in <organization>=<citation>`
- **`pacts.py`**: `CmdPact` (`pact`):
  - `pact list`
  - `pact renounce <being>`
  - `pact propose <mine> to <theirs> kind=<kind>`
  - `pact ratify <pact>`
  - `pact dissolve <pact>`
  - `pact betroth a=<first> b=<second> senior=<senior> junior=<junior>`
  - `pact breakvow <vow> house=<house>`
  - `pact divorce <union>`
- **`progression.py`**: `CmdProgressionUnlock` (`progression`):
  - `progression list`
- **`projects.py`**: `CmdProject` (`project`, also `+project`):
  - `project launch`
  - `project launch <scale>=<campaign>`
- **`quirks.py`**: `CmdQuirk` (`quirk`, also `quirks`):
  - `quirk[/all] list`
  - `quirk set <quirk> [name=<name>] [description=<description>]`
  - `quirk drop <quirk>`
  - `quirk inactive <quirk>`
  - `quirk hide <quirk>`
  - `quirk active <quirk>`
  - `quirk[/shareable] private <quirk>`
  - `quirk rumor <quirk> [level=<number>]`
  - `quirk wellknown <quirk>`
  - `quirk record`
  - `quirk record <quirk>`
  - `quirk note <record>=<note>`
- **`react.py`**: `CmdReact` (`react`):
  - `react kudos <face> [choice=<choice>] [pose=<number>]`
  - `react spread <face> [choice=<choice>] [pose=<number>]`
  - `react witness <face> [choice=<choice>] [pose=<number>]`
- **`relationships.py`**: `CmdRelationship` (`relationship`, also `rel`, `relation`):
  - `relationship neg <who>`
  - `relationship declare <who>=<type> [awareness=<private|clandestine|public>]`
  - `relationship shift <who>=<type> to=<to> [note=<note>]`
  - `relationship end <who>=<type>`
  - `relationship reveal <who>=<type> awareness=<private|clandestine|public>`
  - `relationship ap <who>=<ap>`
  - `relationship advance <who>=<entry>`
  - `relationship summary <who>=<summary>`
- **`progression_rewards.py`**: `CmdRandomScene` (`rscene`, also `randomscene`):
  - `rscene list`
  - `rscene claim <target>`
  - `rscene reroll <target>`
- **`scene.py`**: `CmdScene` (`scene`):
  - `scene capture`
  - `scene capture <position>`
  - `scene decisive cancel`
  - `scene decisive status`
  - `scene decisive <beat>`
- **`showcase.py`**: `CmdShowcase` (`showcase`):
  - `showcase[/off] outfit <outfit>`
- **`gm_props.py`**: `CmdStage` (`stage`):
  - `stage present <substance>`
  - `stage absent <substance>`
- **`standoff.py`**: `CmdStandoff` (`standoff`):
  - `standoff[/soulfray] press <approach> on <group>`
  - `standoff[/soulfray] display <technique> on <group>`
  - `standoff terms <terms> to <group>`
  - `standoff fight`
  - `standoff share <angle> about <group>`
  - `standoff profile`
  - `standoff profile optin`
  - `standoff profile optout`
  - `standoff profile cause <none|predation|orders|hunger|hatred|territory>`
  - `standoff profile drive <drive> [strength=<number>]`
  - `standoff profile drop <drive>`
- **`quirks.py`**: `CmdStruggle` (`struggle`, also `struggles`):
  - `struggle[/all] list`
  - `struggle add [name=<name>] [description=<description>]`
  - `struggle set <quirk> [name=<name>] [description=<description>]`
  - `struggle drop <quirk>`
  - `struggle inactive <quirk>`
  - `struggle hide <quirk>`
  - `struggle active <quirk>`
  - `struggle[/shareable] private <quirk>`
  - `struggle rumor <quirk> [level=<number>]`
  - `struggle wellknown <quirk>`
  - `struggle record`
  - `struggle record <quirk>`
  - `struggle note <record>=<note>`
- **`social/soul_tether.py`**: `CmdTether` (`tether`):
  - `tether bear <partner> resonance=<resonance> [channel=<channel>]`
- **`social/tidings.py`**: `CmdTidings` (`tidings`):
  - `tidings local`
- **`progression.py`**: `CmdTraining` (`train skill`):
  - `train skill list`
- **`evennia_overrides/items.py`**: `CmdWear` (`wear`):
  - `wear outfit <outfit>`
- **`account/sheet.py`**: `CmdSheet` (`@sheet`, also `sheet`):
  - `@sheet secrets <character>`
  - `@sheet relationships <character>`
  - `@sheet standings <character>`
  - `@sheet crime <character>`
  - `@sheet crimes <character>`
  - `@sheet distinctions <character>`
  - `@sheet family <character>`
  - `@sheet kin <character>`
  - `@sheet house <character>`
  - `@sheet request <character>`

### Evennia's own commands that players have
`access` (also `groups`, `hierarchy`), `color`, `password`, `quell` and `unquell`, `quit`, `sessions`,
`style`, `@time` (also `@uptime`), and `look` on the account when no character is puppeted. Before
login: `connect`, `create`, `quit`, `help`, `look`, `info`, `encoding` and `screenreader`. Builder and
staff commands of Evennia that Arx does not override are not listed here.
