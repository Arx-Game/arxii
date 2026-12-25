# Websocket Message Types

This document describes the payload structure for messages exchanged between the frontend client and the backend over the websocket connection.

## `text`

Standard text messages. The payload contains the text and optional channel information.

```json
["text", ["<content>"], { "from_channel": "<channel>?" }]
```

The server types a line with Evennia's tuple form, `msg((text, {"type": kind}))`; the web files it
under that feed kind (`frontend/src/game/feedKinds.ts`), and telnet prints the text alone.

### Place warnings (`warning`, #3771)

A line from a place that tests casts has `"type": "warning"`. The web draws it amber, green when
the frame also has `"tone": "good"`, or red when it has `"tone": "bad"`. No default filter chip owns
the kind, so only All hides it.

A warning that reports a change to the character's own conditions also carries
`"conditions_changed": true`, and the web re-reads the character's conditions and cast cards on any
text frame with it. `place_conditions.tell_condition_change` sends these, once the surrounding
transaction commits, so that re-read sees the saved conditions:

```json
["text", ["<content>"], { "type": "warning", "conditions_changed": true, "tone": "good" }]
```

| Line                                                                | `tone`   | `conditions_changed` |
| ------------------------------------------------------------------- | -------- | -------------------- |
| Arrival description of a place condition                            | absent   | `true`               |
| A resist's Success or Critical Success, an eased stage, added power | `"good"` | `true`               |
| A Critical Failure, a worse stage, corruption, harm, unconscious    | `"bad"`  | `true`               |
| Every other resist, Abyss and mental fatigue line                   | absent   | `true`               |
| Description of a Fortified condition                                | `"good"` | `true`               |
| A Rally that eased a place condition, or a treatment that did       | `"good"` | `true`               |
| A combat Rally that missed an ally who has a place condition        | absent   | absent               |
| The `Your Rally on <name>: <result>` heading before an eased line   | `"good"` | `true`               |
| That heading before a miss: Critical Failure, else absent           | `"bad"`  | absent               |

## `logged_in`

Sent by the server after a successful login.

> **Possibly stale:** future clients may rely solely on HTTP session state and drop this message.

```json
["logged_in", [], {}]
```

## `vn_message`

Visual-novel style message with rich metadata.

```json
[
  "vn_message",
  [],
  {
    "text": "Hello there!",
    "speaker": { "key": "Alice", "id": 1, "avatar_url": null, "display_name": "Alice" },
    "presentation": { "side": "left", "tone": "normal", "emotion": "neutral", "background": null },
    "interaction": { "message_id": "abc123", "allow_reactions": true, "tags": [] },
    "timing": { "timestamp": "2024-01-01T00:00:00Z", "typing_speed": "normal" }
  }
]
```

## `message_reaction`

Represents a reaction to a previous message.

```json
[
  "message_reaction",
  [],
  {
    "message_id": "abc123",
    "reaction": "\uD83D\uDC4D",
    "actor": { "id": 1, "key": "Alice" },
    "counts": { "\uD83D\uDC4D": 3 }
  }
]
```

## `commands`

Sends one or more commands for the frontend client to execute. Each command
object contains the command name and optional parameters and is provided in the
args array.

```json
[
  "commands",
  [{ "command": "open_panel", "params": { "target": "inventory" } }],
  {}
]
```

The web client reads only the `names` list in the frame's kwargs (every name the character can type a command by) and ignores the command objects; see [CommandDescriptor Format](./command_descriptor.md) for their shape and why (ADR-4034).

## `room_state`

Describes the player's current location. The payload includes the room, nearby objects and characters, and exits.

```json
[
  "room_state",
  [],
  {
    "character_name": "Ysmay",
    "room": { "dbref": "#1", "name": "Courtyard", "thumbnail_url": null, "commands": [] },
    "objects": [
      { "dbref": "#2", "name": "Bench", "thumbnail_url": null, "commands": ["sit"] }
    ],
    "exits": [
      { "dbref": "#3", "name": "North", "thumbnail_url": null, "commands": ["north"] }
    ]
  }
]
```

`character_name` is the character whose room this is, as `puppet_changed` names it. A web
client that is still waiting for its own character's room ignores a frame that names another
character: a new connection is first put on the account's remembered character, which may be
the one in another window, and `state_sequence` counts per character (#5759). A
`command_error` for a failed entry carries the same field.

Clients should display placeholder icons when `thumbnail_url` is null.

The payload also carries a viewer-relative `primum` block (#5125):
`{"sensed": [{"substance_id", "substance_name", "step_name"}], "line": "You sense fire Primum: Massive.",
"harvestable": [{"substance_id", "substance_name", "source", "opponent_id", "opponent_name",
"step_name", "check_name"}]}`. It lists only Primum this viewer has perceived, so two viewers
of one room receive different blocks; `line` is empty when nothing is sensed. A slain
opponent in the combat REST payload carries the same offers as `harvest_offers`, one row per
played character who can take them, each with a `character_id`.

The payload also carries a viewer-relative `charge` block (#3771):
`{"sensed": [{"resonance_id", "resonance_name", "affinity_name", "step_name", "from_sighting"}],
"line": "You sense Resonance here: Dread ([PLACEHOLDER] charge step 3)"}`. It lists only resonances this viewer holds or has
sighted in this room, as the staff-written band word and never a number; `line` is empty and
`sensed` is empty when she senses nothing, and the panel draws no heading then.

A place that tests casts (#3771) sends no frame of its own. Its warnings are REST fields (`hint`
lines in a cast card's `surroundings`, `place_hints` on each resonance option, `place_hint` on a
pull payer), a cast result carries `place_lines` (each `{text, card_style}`: `plain`, `strong`, `muted`,
`gain` or `harm`),
and the arrival warning and resist lines reach telnet and the web as `text` frames typed `warning`
(see `text` above).


## Same-connection room-state recovery

The live `/game` client can request a fresh viewer-relative snapshot without
reconnecting:

```json
["request_room_state", [], {"client_request_id": "550e8400-e29b-41d4-a716-446655440000"}]
```

The server sends a normal `room_state` first. It includes `state_epoch` and
monotonic `state_sequence`, and echoes the validated request id as
`resync_request_id`. It then sends a requester-only acknowledgement:

```json
["state_resync", [], {
  "client_request_id": "550e8400-e29b-41d4-a716-446655440000",
  "state_epoch": "<server-epoch>", "state_sequence": 42,
  "room_dbref": "#123", "room_id": 123, "scene_id": 17
}]
```

Errors use stable codes and never echo an invalid id:

```json
["state_resync_error", [], {
  "client_request_id": null, "code": "invalid_request"
}]
```

`retry_after_ms` is included only for `rate_limited`. The client keeps the
request pending for six seconds; a snapshot without its acknowledgement is a
retryable partial success. Portal-parser forms that cannot reach the inputfunc
remain an ingress limitation of the current Evennia websocket seam.
