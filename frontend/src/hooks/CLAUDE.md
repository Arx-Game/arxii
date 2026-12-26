# Hooks - Custom React Hooks

Custom React hooks for game logic, WebSocket management, and utility functions.

## Key Files

### WebSocket Management

- **`useGameSocket.ts`**: Manages WebSocket connections for real-time game communication
- Connection lifecycle, message handling, automatic reconnection

### Message Processing

- **`parseGameMessage.ts`**: Parses incoming WebSocket messages from game server
- **Text frames become feed notes** (#3856): `useGameSocket`'s `dispatchLegacyText`
  turns every `text` frame into an `addFeedNote` with the kind from `kwargs.type`
  (`game/feedKinds.ts`'s `classifyText`) and `kwargs.subject` when the server names
  one. The type rides Evennia's tuple form on the server (`msg((text, {"type":
kind}))`), whose dict becomes the frame's kwargs; a sibling keyword would leave as
  a separate frame the client cannot attach to the line.
- **The staff console's frames** (#3857): `sendConsole(character, line)` echoes the
  line into `consoleLines` (`sent: true`) and sends the same `text` frame with
  `{console: true}` in its kwargs; the server tags every
  `text` frame it sends back while that line runs with `console: true`, and
  `dispatchLegacyText` routes such a frame to `addConsoleLine`, never to a note.
- **The puppet handshake** (#3933): on every socket open `useGameSocket` sends
  `['puppet', [], { character }]`, not the `@ic <name>` text line it used to send.
  The reply is structured, never text: a `puppet_changed` naming **this** socket's
  character sets `session.puppetConfirmed`, a `puppet_changed` for another
  character (a sibling tab switching) is ignored, and a refusal arrives as
  `command_error` and is toasted. Readiness still gates on `room_state`.
- **Wake resume** (#3992, #4026): `resume(character)` replaces a socket that a
  frozen page may have left looking OPEN. It removes the socket from `sockets`,
  marks it in `localCloseIntent`, closes it with `PAGE_RESUME_CLOSE_CODE` (4000)
  and connects again. **The close code must be 1000 or 3000-4999**: a browser
  throws `InvalidAccessError` for anything else, and a socket that was already
  removed from `sockets` then stays open for good (the server's auto-ping keeps
  it alive). That is what 1001 did, one leaked session per resume. It has two callers,
  and each needs evidence. `game/hooks/useWakeResume.ts` needs evidence of a freeze: the
  Page Lifecycle `resume` event, or a heartbeat timer that went silent for
  `FROZEN_GAP_MS`. Time spent in another window is not evidence and must never
  trigger it. `executeAction` needs an action with a request id that got no
  `ACTION_RESULT` within `ANSWER_WAIT_MS` on the socket it was sent on. The test mock rejects illegal close codes the way a browser does.
- **A session the server ends on purpose leaves the world.** Every close the server
  makes is reconnected (#4007: a close code never says who meant it), with one
  exception: the server gives a typed `quit` the reason `quit` or `quit/all`, and a
  staff `boot`, `boot/sid` or `ban` (#5679) that word, and the close handler reads
  `event.reason` against `SERVER_QUIT_CLOSE_REASONS` in `types.ts`. A reason outside
  `ONE_SESSION_CLOSE_REASONS` ends the tab's other characters as well. A match does what "Leave the world"
  (#3818) does: no reconnect, `endSession`, the account refetch, and `/`. Before
  this the backoff reconnected a second later and re-puppeted, so `quit` printed its
  farewell and nothing else happened. A `session_ended` frame carries the line staff's
  close shows, and it goes in a toast because the game screen is about to close.
  **The server side pins this:** `src/web/tests/test_quit_close_reason_parity.py`
  fails when the server's reasons and the client's set differ, or when the Portal
  stops sending the reason on the close frame.
- **Three tags drop a `text` frame** (#3933, ADR-0306). `dispatchLegacyText` adds no
  note when the frame's kwargs carry `interaction_echo: true` (the structured
  Interaction pushed alongside it is the render), `type: 'lifecycle'` (a puppet
  milestone, not story), or `on_entry: true` (the room panel already shows the entry
  look). `logged_in` is silent for the same reason, so it no longer lands in the
  message lane.
- **Every frame type has a case** (#3933). `handlerFor` covers ours, including
  `character_died` (toast), `estate_settlement_opened` (the REST view owns that
  surface), `oob` and `webclient_options` (no Arx meaning).
  `EVENNIA_CONTROL_TYPES` in `types.ts` lists Evennia's own protocol frames
  (channel, ping, ...), which are ignored silently. Anything left is a genuine gap
  in this client: `unknownFrames.ts` records the type name in a bounded in-memory
  list (50 entries, no payload) and `console.warn`s it. It never becomes a feed
  diagnostic, because a protocol gap is for a developer to close and a player
  cannot act on it.
  **The server side pins this:** `src/web/tests/test_message_type_parity.py` fails
  when a `WebsocketMessageType` member is not named in `types.ts`, so adding a
  server frame type forces a client case.
- **Presence refetch** (#4321): when a session becomes ready and when a socket closes,
  `refetchPresence` invalidates `['my-roster-entries']`, now and again 1.5 s later,
  because the roster payload's `session_count`/`room_name` is what every other tab's
  chip and Hall card read, and the server unpuppets a beat after the browser's close
  event. This tab's own chip reads its socket first, so the gap is never visible here.
- **`handleCommandPayload.ts`**: The `commands` frame. Its kwargs carry `names` (#4346),
  every name the character can type a command by, prefix-free and lowercased
  (`Session.commandNames`, read by the composer's `readComposerLine`). A frame without the
  list (the unpuppet frame) clears it. The frame's args are the server's per-command web-form
  descriptors; the client ignores them and stores none (ADR-4034, #4034).
- **`handleRoomStatePayload.ts`**: Updates room state from server messages
- **`handleScenePayload.ts`**: Processes scene-related updates
- **`handleChannelMessagePayload.ts`** (#3299): the `channel_message` frame. It writes the
  row into that channel's cached history (`channels/queries.ts`), never the IC feed. The
  server sends it to every web session on the account, so it dedupes on `message_id`. Own
  messages and lanes on screen get no bump; otherwise `badge` bumps unread, `all` also
  toasts, `none` does neither.
  `handleChannelMessageRemovedPayload` (`channel_message_removed`, staff delete) drops the
  row from that cache.
- **`handleInteractionChangedPayload.ts`** (#4508): the `interaction_changed` frame, ids only.
  It calls `refreshSceneFeedRow` (`scenes/sceneFeedCache.ts`) to refetch that pose for this
  viewer. A 403 or 404 is quiet (the viewer may not see the row); any other failure is reported.
  The live `interaction` frame also refreshes an entrance that already has endorsers, and a row
  that carries a roll (`check_lines`) for the roller's own session and for a staff account (#5381):
  the frame never carries `check_context`, which the server sends only to those readers.

### Utility Hooks

- **`useDebouncedValue.ts`**: Debounced value updates for search/input fields

### Types (`types.ts`)

- TypeScript definitions for hook-related data structures

## Key Features

- **WebSocket abstraction**: Simplifies real-time communication with game server
- **Message parsing**: Structured handling of different message types
- **State synchronization**: Keeps frontend in sync with game server state
- **Connection management**: Automatic reconnection and error handling

## Usage Patterns

Hooks centralize complex WebSocket logic, allowing components to focus on rendering while maintaining real-time game state synchronization.

```typescript
// Example usage
const { socket, connected } = useGameSocket();
const roomState = useRoomState(characterId);
```
