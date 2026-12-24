# Commands — Telnet Compatibility Layer

Reference detail for this folder (commands, flows, history) is in `REFERENCE.md` beside this file.

Thin command layer that parses telnet text input and delegates to Actions.
Commands contain no business logic — all game behavior lives in actions
and service functions.

## Architecture

Commands exist for telnet compatibility only. The web frontend bypasses
commands entirely and calls `dispatch_player_action()`.

```
Telnet (ArxCommand):      text → command.parse() → command.func() → action.run()
Telnet (DispatchCommand): text → command.parse() → command.func() → dispatch_player_action()
Web:                      frontend → websocket → action dispatcher → dispatch_player_action()
```

`dispatch_player_action()` routes by backend: REGISTRY → `action.run()`,
CHALLENGE → `resolve_challenge()`, COMBAT → `declare_action()`/`resolve_round()`,
SCENE_ADAPTIVE → immediate or declaration-deferred depending on round context.
Use `DispatchCommand` whenever the command must reach a CHALLENGE, COMBAT, or
SCENE_ADAPTIVE backend.

**A challenge whose card can kill asks a telnet player to send the command again (#5373).** The
first time a telnet player dispatches a challenge approach whose check card has `can_kill`,
`dispatch_player_action` prints the card line (`world.checks.text.card_text`) and "Send the command
again to go ahead." and rolls nothing (`_telnet_challenge_confirmation`,
`actions/player_interface.py`); the second send of the same approach on the same challenge rolls.
The waiting confirmation is a `PendingChallenge` in `commands/pending_actions.py`, the module that
also holds the soulfray cast's `PendingCast`; one slot per character, and registering either kind
replaces what was waiting. The web is unchanged.

## Key Files

### `command.py`
- **`ArxCommand`**: Base command class for REGISTRY actions
  - `action`: The Action instance this command delegates to
  - `resolve_action_args()`: Override to parse telnet text into action kwargs
  - There is no name-to-object lookup on the command (`search_or_raise` was removed, #5350).
    An input's shape finds the name. A command that must read the name before its action is
    known (`apply`) calls `actions.inputs.binding.find_named(actor, shape, typed)`, which
    refuses as a bound input does.
  - `func()`: Calls `resolve_action_args()` → `action.run()` → sends result to caller
  - **Switches are opt-in: a command that reads `self.switches` sets
    `takes_switches = True`.** `parse()` then splits them off the arguments through
    `split_switches`: `market/finish 12` gives `switches == ["finish"]` (lower-cased) and
    `args == " 12"`, the leading space being the shape `args` has with no switch. A switch
    ends at whitespace or at `=`: `ceremony/sermon=The Tide` is the switch `sermon` and the
    rest `=The Tide` (#3657 tranche 16: it had taken `sermon=The`, lower-cased, so a rite
    with no honoree and a named being was an unknown subverb; the fuzz contract in
    `integration_tests/fuzz/test_command_parsing.py` pins it). Every
    other command gets its typed line untouched. Splitting for all of them would drop an
    unread switch and run the rest (`retire/x` would retire), and `CmdNoMatch` is handed
    the whole unmatched line as `args`, slash included. Evennia's base `Command.parse`
    does nothing; only its `MuxCommand` reads switches, so before #4352 every `ArxCommand`
    that read `self.switches` raised `AttributeError` when typed (`emit` among them, and
    with it the web composer's Emit mode), and the ones that read it through `getattr`
    ran their switch-less branch (`home/set` recalled the character home). `switches`
    defaults to `()` for a command built and run by hand, so read `self.switches`
    directly, never through `getattr`. A command on Evennia's bare `Command` that takes
    switches needs the same `parse()` (`CmdSheet` has it, and refuses an unknown
    section). `tests/test_command_switches.py` types lines through Evennia's command
    handler, and its guard fails when an `ArxCommand`'s `takes_switches` disagrees with
    whether its code reads `.switches`, either way. A test that sets `cmd.switches` by
    hand never runs the parser, which is how this went unnoticed.
  - `feed_kind` / `send_result()` (#3856): a command that declares `feed_kind = "look"`
    or `"item"` sends its result through Evennia's tuple form,
    `msg((text, {"type": kind}))`, whose dict becomes the `text` frame's kwargs on the
    web; the client's `classifyText` sorts notes by it. A failed result and every
    `CommandError` are typed `error` whatever the kind (the concealed-target and
    absent-target refusals must stay indistinguishable on the wire, type included);
    `command_error` still goes out as its own structured frame. A command with no
    kind sends the plain line it always did. Never `msg(text, type=kind)`: the
    session handler emits every top-level keyword as a separate frame the client
    cannot attach to the line. Telnet ignores the option.
- **`DispatchCommand(ArxCommand)`**: Base class for commands that ride the player-action dispatcher
  - `resolve_action_ref()`: Override to return an `ActionRef` (backend + params)
  - `resolve_action_args()`: Override to return extra kwargs passed alongside the ref
  - `func()`: Calls `dispatch_player_action(caller, ref, kwargs)` — the same seam the web uses
  - `_report_dispatch_result()`: Sends the caller a deferred-round confirmation or inline result

### When to subclass `DispatchCommand` vs `ArxCommand`

| Use | Base class |
|---|---|
| REGISTRY action (most look/say/move/item commands) | `ArxCommand` |
| CHALLENGE backend (dungeon puzzle challenges — requires `challenge_instance_id`) | `DispatchCommand` |
| SCENE_ADAPTIVE action (technique cast, works in and out of combat) | `DispatchCommand` |
| COMBAT backend (technique declaration into the current round) | `DispatchCommand` |

Both bases stay thin: no business logic in commands — all behavior lives in
actions, backends, and service functions.

### Command Files

The per-command descriptions (grammar, actions, flows, history) are in `REFERENCE.md`. These
excerpts from them are the traps that apply to any command in this folder:

- **`evennia_overrides/system.py`**: `CmdNoMatch` (#3856) — the `CMD_NOMATCH` system
  command in `CharacterCmdSet`. Evennia's own no-match reply is an untyped `text`
  frame the web client could not place, so it was silent there; this reproduces
  Evennia's wording (near-miss suggestions via `string_suggestions`, double-quoted,
  joined with "or") and sends it typed `error`. Telnet output is byte-identical. Also
  `CmdAccounts` (#3657 tranche 12): Evennia's staff `@accounts` listing without its
  `@account` alias. A cmdset merge treats two commands as the same one when any key or alias
  is shared, and the character cmdset outranks the account cmdset, so the alias swallowed the
  player's `account` command (`account/account_info.py`): a puppeting player typing `account`
  or `account email <address>` reached the Admin-locked listing and was told "Command
  'account' is not available". Staff type `@accounts` in full.

  `CmdPage` takes its
  sender from the session's puppet, or from the caller when the caller is a character and
  no session is on the line (#3657: with no sender, the block and mute checks ran against
  nobody and a blocked player's page was delivered). Its quiet-mode checks key the
  allow-list off the caller's account whichever shape the caller takes: `page` sits in the
  `AccountCmdSet`, but a player typing it through a puppet reaches it with the character as
  `self.caller` (only a session with no puppet gives the account), and the check had compared
  the character's pk against account ids, so a hidden player's allow-list never let anyone
  through (#3657 tranche 5). Every player path of `page` is typed in
  `integration_tests/test_faces_silences_and_the_floor_journeys.py`; `tests/test_cmd_page.py`
  keeps only the web form descriptor.

- **`duels.py`**: `CmdDuel` (`duel`, #1492) — the PC-vs-PC duel-lifecycle namespace. One command
  routes a leading subverb (`duel challenge <name>` / `accept [id]` / `decline [id]` /
  `withdraw [id]` / `risk`) to a REGISTRY `ActionRef` and dispatches through `dispatch_player_action` —
  the same seam the web uses — reaching the already-built duel Actions in
  `actions/definitions/duels.py` (`challenge`/`accept`/`decline`/`withdraw`/`acknowledge_risk`). Bare
  `duel` prints a status hub (pending incoming/outgoing challenges + active-duel state). Namespaced —
  not bare keys — because `accept`/`decline` collide with `CmdAccept`/`CmdDeny`; mirrors `CmdCombat`'s
  subverb routing. `yield` (concede an active duel) stays on `combat yield` (#1453); the hub points to
  it.

- **`motif.py`**: `CmdMotif` (`motif`, #2030) — the player-facing Motif style-binding
  namespace. One `DispatchCommand` routes a leading subverb to a REGISTRY `ActionRef`
  and dispatches through `dispatch_player_action` — the same seam the web
  `MotifStyleViewSet` uses — reaching the 3 Actions in
  `actions/definitions/motif_style.py`. Bare `motif`/`motif list` lists the caller's
  current style bindings. Grammar: `motif bindstyle <style>=<resonance>`,
  `motif unbindstyle <style>`. Style/resonance lookup is exact-name matching
  (case-insensitive), since Evennia's partial/fuzzy search is broken on PostgreSQL.

- **`evennia_overrides/builder.py`**: `CmdDig`, `CmdOpen`, `CmdLink`, `CmdUnlink` (Evennia overrides)
  and `CmdDesc` (#4329, ADR-4329): Evennia's `desc` wrote the `desc` Attribute, which
  nothing renders, and still answered "The description was set on ...". The override
  keeps Evennia's permission checks (`control` or `edit` access) and `/edit` line
  editor but writes through `write_description`: a character's text to its sheet via the
  versioned `set_physical_description` (edited_by = the staff account), an item's to its
  `ItemInstance.custom_description`, any other object's to `ObjectDisplayData` via
  `set_permanent_description`. Evennia's `setdesc` (any player, own character) is removed
  from `CharacterCmdSet` for the same reason. `CmdSet.remove` matches the key exactly, so
  the removal tuple must spell Evennia's key (`"@desc"`, not `"desc"`).
  The rest of the stock builder commands that wrote only Evennia's stores (#4338):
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
  `tests/test_builder_stock_commands.py` are gone. Their "without permission" tests called
  `func()` past the `cmd:perm(Builder)` lock; a player typing `desc`, `@set` or `@name` is
  told the command is not available and never reaches the permission line inside.

- **`sheet.py`**: `CmdSheet` — the character sheet **hub**. Bare `sheet` shows the overview;
  `sheet/<section>` dispatches to a section (mirroring the web sheet tabs). The sheet is the
  baseline for a character and sections (secrets, and — as built — renown, relationships, society
  standings, covenant, magic) hang off it. Add a section: write a renderer in `sheet_sections.py`
  and register it in `SHEET_SECTIONS` — **don't** add a standalone `+command`.

### Frontend Integration
- **`frontend.py`**: `FrontendMetadataMixin` — for non-action commands (builder, page)
- **`utils/__init__.py`**: `serialize_cmdset()` — serializes cmdset for frontend (only
  commands with a web form). `command_names()` (#4346) — every key and alias the
  object and its account can run (the `cmd` lock checked), lowercased with
  `CMD_IGNORE_PREFIXES` stripped the way Evennia's parser matches them, Evennia's
  `__` system commands left out (the session cmdset is not read, so `@sessions`
  is held on the web; `/sessions` reaches it). `commands_frame()` builds the
  `commands` frame from both: `session.msg(commands=commands_frame(obj))`,
  descriptors as args, `names` in kwargs. It is sent on puppet, to the
  character's sessions, and on login, to the logging-in window only (#4346: the
  account's frame has no character commands, and sent to every window it emptied
  a sibling tab's list). `CmdSetHandler` (`evennia_overrides/cmdset_handler.py`)
  re-sends it on a cmdset change but is not installed on any typeclass, so the
  names are as of the last puppet. The web composer reads them to tell `@desc`
  from `@Nyx`.
- **`serializers.py`**: `CommandSerializer` — DRF serializer for command payloads

### Other
- **`default_cmdsets.py`**: Command set registration
- **`exceptions.py`**: `CommandError` — raised for invalid input
- **`parsing.py`**: `parse_targets_from_text` — the leading `@Nyx,@Bob` target list
  `say`, `pose`, `emit` and `tt` read. After `@`, the longest name of somebody here that
  the line spells out in full is the target, in any case; when none fits, `@` reads one
  word (#5703). Somebody here is a person the one typing perceives, by a name they may know
  (`name_search.names_here`), so an unseen person's name reads as a name nobody has. The
  list is stripped even when no name resolves (telnet keeps that, per the #4346 ruling; the
  web composer holds such a line before it is sent). A leading `@@` is the escape
  (#4346): one `@` is kept and nobody is targeted. `parse_key_values` — the shared
  `key=value` tokenizer.
- **`descriptors.py`**: Serializable command/dispatcher descriptors

## Adding a New Command

**A command declares `forms`; it parses nothing itself (#5350, ADR-5350).** The
`command-forms` hook (`tools/lint_command_forms.py`) rejects a class that sets a `key` and
has no `forms`.

1. Create the Action first (see `src/actions/CLAUDE.md`) and declare its `inputs` (and `needs`).
   The kinds, shapes, forms and shared refusals are in `docs/systems/command-syntax.md`.
2. Create a command class inheriting from `ArxCommand`.
3. Set `key`, `aliases`, `locks`, and `forms = (Form("<pattern>", ActionClass, sub_verb=...), ...)`.
   The usage line is generated from them; never write a `Usage:` block, and never override
   `resolve_action_args()` to read text.
4. Add to the appropriate cmdset in `default_cmdsets.py`.

Rules that hold for every form:

- Typed words are plain words: no clause word, switch, option or sub-verb holds an underscore
  (`there=`, `/noabout`). A client that sends another key keeps it through `kwarg_for_web`,
  `sent_as`, `text_keys` or `id_keys` on the input.
- A flag is a switch (`cast/openly`). A `Choice` or `Number` is typed `name=value`. A `Text` takes
  the rest of the line, or sits in a named clause (`note=<words>`) that runs to the next `name=`
  word.
- Never find a person, item or row by name in a command: the input's shape does it, and several
  matches give the one numbered list.
- Never write a refusal for a target that cannot be used: raise the shared line (`not_found`,
  "That is not a valid target.", "That cannot be done now." with a `RefusalReason`).
- A command that usually sets a state shows that state when typed with no argument, and
  changes nothing (`feel` lists what the character feels; `feel clear` clears it). Owner ruling
  2026-12-21.
- A docstring never spells the typed lines again (no ``feel <mood> because <reason>`` inside
  the prose): help prints the generated usage lines above it. The prose says in plain words
  what the command does, and names things as a player would ("your mood", never "the word").
- A docstring is the help a player reads on telnet, and the owner reads it as closely as any
  other player line (rulings of 2026-12-21, on `feel` and `calm`). Its first sentence says what
  the command does ("Add something your character feels for the current scene.", never "Say
  what your character feels": nothing is said aloud). It never opens with a price or an
  exception. It has no shorthand for a typed line ("with no name", "feel alone"): it says what
  to type, with the command in single quotes ("To calm yourself, type 'calm' by itself."). It
  has no sentence for the form with no argument when that form only lists, and no closing
  paragraph about who is shown what. Send every new or changed docstring to the
  `plain-prose-reviewer` agent before the owner sees it.
- A usage line does not print `[name=<number>]` for an input that a longer form of the same
  line writes as a word (`usage._shown_options`).
- A command that truly cannot fit carries `# noqa: COMMAND_FORMS - <reason>` on its class line.
  "No action" is not a reason (a listing gets a thin listing action); no acting character,
  Evennia's own builder grammar, and a family whose sub-verbs call services with no action yet are.

## Telnet input markup (`%r` / `%t`)

Telnet is line-oriented, so MU* players embed newlines/tabs in a single line of
input with MUSH markup: `%r` (also `%R`) → newline, `%t` (`%T`) → tab, `%b`
(`%B`) → non-breaking space (U+00A0), `%%` → literal `%`. This is normalized to real `\n`/`\t` at the telnet input boundary
in `server/conf/inputfuncs.py:text` (converter: `server/conf/mush_markup.py`)
**before** command parsing, and only for telnet-family sessions — websocket/ajax
(the React frontend) is untouched. Because conversion happens at input, stored
text carries real newlines and renders correctly on telnet, live web messages,
and REST-read fields. Do **not** re-add `%r`/`%t` as an output-side ANSI alias.

## Typed ally names (#5403)

A command that matches a typed ally name against combat, battle or companion rows (`combat`,
`combat_maneuvers`, `battle`, `companion`) calls `rows_named(self.caller, rows, name,
character=...)` from `world/scenes/name_search.py`. The worn face's name always matches and the
real key matches only for the character, staff, a GM acting as a GM or a viewer who has seen
through the mask. Never filter on `character_sheet__character__db_key` for a name a player types.

A command that names a face across the whole game uses `world/scenes/known_faces.py`, never
`Persona.objects.filter(name__iexact=...)`: `faces_named` for a record about a person (`keepsake
... person`, a commission, `craft ... for=`, `frame`), `contact_faces_named` for typed contact
(`hire ... as`, `vault access add`, `event invite`), and `listed_faces_named` for a missive, which
never addresses a temporary mask. Each answers with exactly the face named. A reply or room line names a found character with `target.get_display_name(viewer)`, or
`msg_contents` with `mapping=` for a room, never `target.key`. The three person services are
described in `world/scenes/CLAUDE.md` (ADR-5403-C).

A GM acts as a GM through a GM or staff character (`is_story_runner`), and `caller.search` finds a
masked character by real name for that character too. A GM tool run from an ordinary character
asks `world/scenes/real_person.py` once GM standing has passed its gate: `find_for_gm_tool`
(`grant_item`, `gm_award_distinction`, `gm_apply_shade`, `gm summon`, the `story` character
lookup, `moment tag`) or `sheet_in_room_for_gm_tool`. A gate that also admits a scene owner or a
story owner passes `gate_passed=` so only GM standing gets the real name. A new GM tool that
finds a character by a typed name does the same.
