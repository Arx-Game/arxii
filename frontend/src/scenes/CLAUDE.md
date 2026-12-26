# Scenes - Scene Management Interface

Scene management interface for RP (roleplay) scenes with filtering, viewing, and participation tracking.

## Key Directories

### `components/`

- **`SceneHeader.tsx`**: Scene title and metadata display. Renders the scene room's art
  (`scene.art_url`, #3556) as a scrimmed banner behind the title when present; nothing when
  the room has no art (render-or-vanish, never a card). See `docs/systems/scenes.md`'s
  "Room art backdrop" section.
- **`SceneTacticalMap.tsx`**: wraps `frontend/src/areas/components/TacticalMap.tsx`, passing
  `scene.art_url` as its `artUrl` prop for the same room-art backdrop behind the node graph
  (#3556). Outside a fight only: during an encounter the scene page's map is `CombatMainMap`
  (`frontend/src/combat/components/`), in the left column above the pose log, and
  `SceneTacticalMap` is not mounted (#4670). `CombatTacticalMap.tsx` no longer uses `TacticalMap`;
  it draws the SVG `BattleMap` (place areas, terrain art, tokens on squares).
- **`SceneMessages.tsx`**: Scene interaction/dialogue display using the Interaction system;
  passes `onReply` through to each pose's play menu (#4128).
- **`PoseUnit.tsx`** (POSE branch since #4128, ADR-4128): one prose line. The avatar floats
  left as an indent (`[data-pose-avatar]`, `data-testid="pose-avatar"`), the first line
  starts beside it and later lines wrap back under it; paragraph breaks are kept
  (`whitespace-pre-line`); the time is a hover-only `<time>` at the top right; no header
  row, role label or bubble, a hover tint instead. Left-click on the avatar, and on the
  name that opens the line (`[data-pose-actor]`, `data-testid="pose-actor"`, through
  `ActorLine`'s `renderName`; #4791), is `PersonaMenu` with `poseActions` (Reply, Kudos,
  "Add @Name") first and `contextMenu={false}`, since the right button belongs to
  `FeedBlockFrame`'s sorting menu, which both open at once. "Add @Name" calls
  `onAddTarget`, which puts `@Name` in the composer; it is left out of the viewer's own lines
  and of a page with no composer, such as a finished scene's. It is a menu item and never a
  double-click: the menu is modal, so it takes the second press (#4793). A read-only line
  renders both plain. A companion pose's name is the
  companion's and its menu is the owner's, as the avatar's is (a companion has no face or
  menu of its own, #3294); it keeps its "(via <owner>)" tell after the line. Action chips, the parent chip, reactions, badges,
  nominate and endorsements keep their places after the text. The ACTION, OUTCOME and
  narration branches are unchanged.
- **`ActMarkChips.tsx`** (#5327): the chips of a marked pose, one per resonance marked, the
  resonance beside the act label, from `Interaction.act_marks` (the feed row and the live frame carry them from one builder).
  Struck through with "Reward undone by the scene's GM" or "by staff" once undone; "Undo reward"
  (`useUndoResonanceGrant`, `POST /api/magic/resonance-grants/<id>/undo/`) shows only where `can_undo` is
  true and the line is not read-only. Mounted by `PoseUnit` after the prose.
- **The Context of a roll** (#5381, `frontend/src/quirks/`): `components/CheckContext.tsx` is the one
  menu every roll set-up mounts. It reads the active character's own active goals
  (`GET /api/goals/my-goals/`), likes and struggles (`GET /api/quirks/my-quirks/`) and reveries
  (`GET /api/quirks/reveries/`), and offers one goal, one quirk under Likes and Struggles, and one
  "Reverie" checkbox with held/limit, disabled at 0 held. It shows no select it has no rows for, and
  nothing at all for a character with no entries, no reverie held and no control from the set-up. A
  set-up places its own controls for the same roll in it as children (`ContextField`: "Effort",
  "Thread"). What goes out is `checkContextFields(draft)` (`tag_goal_id`, `tag_quirk_id`,
  `spend_reverie`, each only when set), or `entryTagFields(draft)` for a pose with no roll. Mounted by
  `ActionPanel` (at the top with the effort, closed, for an action with no target; in the card of a
  targeted action once its target is chosen, open, with the effort and the thread pull; and in the cast
  card with the thread pull, open),
  `SelfCheckPanel`, `CheckCallPromptCard` (a check a GM called, sent with `answer_check_call`), the
  mission `BeatCard`, the combat `ActionDeclarationCard` (focused slot, beside
  the pull) and the composer (`CommandInput`, with the resonance mark, `rolls` only while an action is
  attached). The persona menu's own actions dispatch at once and carry no Context. In `ActionPanel`
  choosing a target sends nothing: the action's card (`action-set-up`) shows the Context, and its "Thread"
  block is the cast's `ThreadPullPicker` driven by `useCastPullSelection({social: true})` (no technique,
  `exclude_gift`, no burn), shown only for an action the server charges a pull for (it has an
  `action_template` and is not a treatment). The card's button sends `pull {tier, thread_ids, payers}`
  with the three Context fields. A boon reaches the card after its ask form.
- **An action's set-up** (#5381): `hooks/useActionSetUp.ts` holds the effort, the thread pull and the
  aim of an action on someone, and `components/ActionSetUpFields.tsx` draws them inside the Context
  (`EffortField`, the "Thread" block, `AimField`). The action panel's card and the composer both use
  them, so an action attached in the composer goes out with what the card sends, the pull included.
  The composer mounts `components/AttachedActionSetUp.tsx` only while an action on someone is
  attached, keyed by the action and its target; it owns the hook, so closing the Context keeps the
  picks, and the composer asks it for the fields through a ref. The aim is one short text field
  (`action-aim`, 120 characters, a placeholder and no label), shown for an action with a template
  (`takesAim`): the tail of the sentence the server writes. `createActionRequest` takes `aim` and
  `interaction_request_id`, the `client_request_id` of the pose, say, whisper or table talk the
  action was sent with; the pages pass it from `onSubmitAction`'s second argument. The composer
  sends an attached action once that send is acknowledged, for every kind of send. The consent
  prompt shows the request's `attempt_line` when the initiator wrote an aim.
- **A pending action on a row** (#5381): `PoseUnit` draws each entry of the row's `pending_actions`
  under the text of the pose, say, whisper or table talk the action was sent with
  (`pending-action-line`), the sentence the server wrote for this viewer ("<Actor> is trying to
  <act> <target>[ <aim>]."). The page shows `line` as sent and builds none of it. A live frame
  carries none; the `interaction_changed` frame the server sends when the request is made or
  answered reads the row again, so the line appears and goes without a reload. The result is its
  own row.
- **`quirks/components/CheckContextChips.tsx`** (#5381): the chips of a tagged roll, "Goal: <name>",
  "Like: <name>", "Struggle: <name>" and "Reverie", drawn by `PoseUnit` beside the check lines from the
  row's `check_context`. The three kind names come from `quirks/labels.ts` (`ENTRY_LABELS`), the one
  place the web spells them (ADR-5381-I); the Context menu's groups, the quirk rows of Final Touches
  and the load error read them there too. A component never types a kind's name:
  `quirks/labels.test.tsx` swaps the rows for other names and fails for one that does. It draws what the server sent this viewer and works nothing out: the server
  sends the tags to the entry's own player and staff, the reverie to the roller, the scene's GM and
  staff, and null to everyone else. A live frame never carries the field, so `handleInteractionPayload`
  reads a live row with a roll again (`refreshSceneFeedRow`) for its roller's own session and for a
  staff account, and the composer reads its own pose again once a tagged pose lands.
- **`EndorsementControl.tsx`** (#5327): for `kind='pose'` the Endorse menu lists every resonance from the
  resonance catalog under its affinity name (never `endorsable_resonances`, which entry and style
  endorsements still use). A pick on a pose that named no resonance waits for the poser: the endorser
  sees a dashed chip, the resonance beside "waiting for <Name>", with Change (the same menu, `useChangePoseEndorsement`)
  and Withdraw; the poser, the scene's GM and staff see "<Name> proposed <Resonance>" with Accept and
  Decline (`useAnswerPoseEndorsement`), both from `Interaction.pending_picks` (`mine` / `can_answer`; the
  server sends them to nobody else). A pose that named its own resonance keeps the one-click "Endorse their X".
  The menu is withheld once the pose carries any mark, an undone one included (the server refuses it). `DramaticMomentTagDialog` has a second picker
  naming the resonance the tag pays (any resonance, the moment type's own showing until the GM picks another).
- **`hooks/useKudos.ts`** (#2031, #4128): the first kudos on a pose, lazily opening its
  kudos window and recording the reaction in one call; was `ReactionStrip`'s standalone
  chip, now the play menu's Kudos item. An opened kudos window still renders as a strip row.
- **`ActorLine.tsx`** (#3858, ADR-0299): the body of a pose or say, the server's `line` (the
  actor in the sentence) through `FormattedContent`, with the leading name set semibold
  when the line opens with the card's own name (the companion's for a companion pose); a row
  without a line renders its `content`. Used by `PoseUnit` and the game's `ExplorationReader`.
  Presentation only: the name is the one the server sent, never a second formatter. The
  optional `renderName` (#4791) wraps the found name in the caller's play menu; it is never
  called for a line that does not open with the name, which renders as sent.
- **`actionRoute.ts`** (#5777): how an action leaves the page, read from `ref.backend` by the
  action panel, the persona menu and the composer's list. A list shows only what its control can
  send, and a request always names somebody: a control with no target yet opens `TargetPicker`.
  Never test `ref.backend` in a list again, and take a list's React key from `actionListKey`.
- **`ActionPanel.tsx`**: Scene action request panel. An action that asks nobody (a challenge
  approach, a capability used on an object, an action with no `target_spec`) resolves through the
  dispatch endpoint (`useDispatchPlayerAction`), never a scene action request (#4606, #5777).
  Since #4675 `ActionPanel` and `ActionAttachment` drop registry entries that `isMapOnlyAction`
  (`combat/roundActionHelpers.ts`) names: those carrying `position_id` or `feature_id` (moves, stunts, GM
  place), `gm_attach_feature` and the four battle entries `StagingPanel` has forms for. They belong to
  the battle map, the combat panels and the battle page, and their stable ids
  include the position and feature so two stunts never share a key. `fetchAvailableActions` asks for
  `page_size=100`. An action that carries a `check_card` shows it (`CheckCard`) before it rolls and
  rolls on the click after it (`Roll`); a targeted one passes the card to `TargetPicker`, which draws it
  above the list (#5373). The battle map's feature layer and `GMFeatureControls` are described in
  `docs/systems/areas.md`, "Features and stunts".
- **Place state refresh** (#3771): `refreshPlaceState` (`frontend/src/conditions/queries.ts`)
  re-reads her own conditions, an open condition box (#5560), the castable techniques and the
  available actions. It runs on a
  move to another room (`useGameSocket`), on a text frame tagged `conditions_changed`, and after
  a cast, a Break Free or a Rally. `ActionPanel` also re-reads the castable list when a technique's
  card opens, and the card draws the freshest copy of the picked technique. A move to another
  room also marks the kindled resonances stale (`refreshKindledResonances`), mounted or not.
  Both refreshes go through `readAgain` (`frontend/src/lib/readAgain.ts`), which cancels a read
  that is still running before it invalidates: an invalidate alone reuses a first read that has
  no data yet and keeps its answer from before the change.
  "Conditions" (`OwnConditionsPanel`) is mounted by `GamePage` and `SceneDetailPage` while no
  combat rail shows, and by `CombatTurnPanel` for a watcher, a standoff and a concluded fight.
  The combat turn (`YourTurn`) names every condition on her own participant row, with Break Free
  where it allows one.
- **`ActionResult.tsx`**: the component that draws a structured action result. No screen mounts it today: the feed draws a roll as a check line (`CheckLine` in `frontend/src/checks/`, from the row's `check_lines`). What an action did to its performer besides the roll (the soulfray stage, the mishap, the anima a ritual recovered) is `ActionResultNotes.tsx`. The cast result panel draws it, `showActionResponse` toasts it after every control that sends an action, with the change in an NPC's regard (held until a spinning wheel lands), and `ActionResult` draws it too.
- **`ContainmentPanel.tsx`** (#5347): what a cast's Abyss past safe did (power line, how far past safe, containment roll outcome, numbered lines for what landed). One component drawn by both the scene cast panel's result (`ActionPanel.tsx`, `cast-ledger-result`) and `ActionResult`'s structured path; it shows nothing when the cast has no `containment_lines`.
- **`ConsentPrompt.tsx`**: Consent prompt for scene actions. An `anima_ritual` request reads "<Name> asks you to take part in their ritual." followed by the request's `ritual_partner_effect` (#5181). The persona menu's scene group offers "Anima ritual" against the chosen persona only when the menu payload's `anima_ritual_available` is true (the viewer has a ritual set up and has not performed it in the scene); a race still shows the server's own refusal sentence.
- **`PersonaMenu.tsx`** (#4030): The one action menu for a persona — right-click
  (Radix `ContextMenu`) anywhere, plus an optional left-click `DropdownMenu`
  trigger (`leftClick` prop, today's name-click). Since #4128 `contextMenu={false}`
  turns the right-click trigger off (a pose line's right button is the sorting menu)
  and `poseActions` lists Reply, Kudos and "Add @Name" as the first group when opened from a pose. Fed only a persona id; its
  content (Look, View sheet, and every other item/group) is composed entirely
  by `GET /api/actions/characters/<characterId>/personas/<personaId>/menu/`
  (`frontend/src/game/persona-menu/personaMenuApi.ts`) — no client-side `canX`
  gating and no scene cache read for availability. Replaces the scene-bound
  `PersonaContextMenu` and the never-wired `EntityContextMenu`.
  The `rally` item (#3771) carries the target's visible conditions and opens `RallyDialog`, which
  dispatches the registry action `rally` with `{target: <persona id>, condition_id}`. An item that
  lists no condition (the combat Rally) is sent straight away with `{target}` and opens no dialog.
- **`PlaceBar.tsx`**: Place bar for sub-location display

### `pages/`

- **`ScenesListPage.tsx`**: Browsable scenes list with status filtering
- **`SceneDetailPage.tsx`**: Detailed scene view with interactions and participants

## Key Files

### API Integration

- **`queries.ts`**: React Query hooks for scene and interaction data
- **`types.ts`**: TypeScript definitions for scene and interaction data structures
- **`hooks/useThreading.ts`** (#5778): `getThreadKey` asks who could read a line before it asks
  which thread the line is stored in. Keep that order: the composer takes its audience from the
  key, and a private line under a thread's key would be answered to the whole room.
- **`sceneFeedCache.ts`** (#4508): the one home of the scene feed's query keys
  (`sceneFeedAllKey`, `sceneFeedSceneKey`, `sceneFeedQueryKey`, scene id second) and
  `refreshSceneFeedRow`. Every feed read, write to the cache and invalidation goes through it;
  never spell the key inline, or an invalidation will miss the feed.

## Key Features

- **Scene Browsing**: Filter scenes by status (Active/Paused/Finished)
- **Scene Details**: View scene interactions and participant list
- **Real-time Updates**: Active scenes update via WebSocket
- **Participation Tracking**: Character involvement with persona support
- **Interactions**: All RP content recorded via the Interaction system

## Integration Points

- **Backend Models**: Direct integration with world.scenes Django models
- **WebSocket**: Real-time updates for active scenes
- **Stories System**: Scenes linked to story episodes
- **Character System**: Persona integration for disguised participation
