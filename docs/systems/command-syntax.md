# Command syntax: inputs, forms and shared refusals

Built in #5350 (ADR-5350). Every telnet command reads its line through one parser, and every
action that a command or the web reaches names what it takes as inputs. Before this, each
command parsed its own text, so the same mistake was refused in a dozen different words and a
name that matched two things was handled a dozen ways.

## At a glance

- An **action** declares `inputs` (what it takes) and `needs` (what the actor must have for the
  act at all). A **command** declares `forms` (where those inputs sit in a typed line).
- `bind_inputs` (`src/actions/inputs/binding.py`) is the one place an input is found, read and
  checked. A typed line and a web payload both go through it.
- `parse_line` (`src/commands/syntax/forms.py`) is the one parser. Usage lines are generated
  from the forms (`src/commands/syntax/usage.py`); no command writes one by hand.
- Refusals are a short set of shared lines in `src/actions/errors.py`, plus a reason template.
  No action writes its own refusal for a target it could not use.
- The `command-forms` pre-commit hook (`tools/lint_command_forms.py`) rejects a command that
  sets a `key` and declares no `forms`.

## Input kinds

All kinds live in `src/actions/inputs/kinds.py`. They are the only ones; a new kind needs the
owner.

| Kind | What it is | Typed as |
|---|---|---|
| `Target` | who or what the act is aimed at; `default=` is the shape used when none is given | words in the head or a clause |
| `Tool` | what the actor acts with: a technique, a wielded weapon | words in the head or a clause |
| `Record` | a row the game showed the actor, by id or name: a request, an offer, a template | a name, or the number a list printed |
| `Choice` | one value from a fixed list (`enum=`) | `name=value`, the value in any case |
| `Number` | a whole number with `minimum=` and optional `maximum=`; a `reader=` turns typed text such as `5s` into one | `name=value` |
| `Flag` | on or off | a switch: `/openly` |
| `Text` | words as typed | the rest of the line, or a named clause (below) |

Two additions change how a value is typed, and nothing else does:

- `many=True` takes a list. A player types comma-separated entries and the web sends a list.
  Each entry is found and checked as one value would be, and the first entry that fails refuses,
  quoting that entry.
- `Pair(first, second)` is one value made of two parts, typed `a:b` and bound to
  `PairValue(first, second)`. Each half is any kind, found and checked by that kind, and a
  refusal quotes the half that failed. The whole entry is tried as a name first, then each colon
  from the left, so a name that holds a colon still resolves. `optional_second=True` lets the
  second half be left out. On the web a pair is a dict keyed by the halves' `kwarg_for_web`
  (`{"resonance_id": 4, "points": 3}`), or a list of them with `many`.

`cast` is why these two exist. Its pull (with a paying resonance) and its burn are lists of
pairs, and every spelling players typed before is kept.

Every kind also carries `optional`, `kwarg_for_web`, `many`, `wire`, `text_keys` and `label`.

## Shapes

A **shape** (`src/actions/inputs/shapes.py`) is the one rule for what a `Target`, `Tool` or
`Record` may be. It has three rule methods and a few reads:

- `admits(actor, value, bound)` is the rule.
- `named(actor, text, bound)` finds what typed text names among what `admits` passes, so a
  concealed character is never listed or counted.
- `offered(actor, bound)` is the web picker's list. It comes from the same rule.
- `lookup_id(actor, raw_id, suffix)` reads a web id; `admits` always checks the result, so an id
  for something out of reach reads like an id nobody has.
- `reads` names the inputs the shape needs bound first. An action declares each of them before
  the input that holds the shape, and a test fails when it does not.
- `web_suffixes` lists the id suffixes the web may send, one per kind of thing the shape
  covers (`id`, `persona_id`, `game_object_id`).

A shape that cannot be read for the actor at this moment says why (`closed_to`), and
`bind_inputs` refuses with that line before looking anything up, so a closed moment never reads
as a name not found. An optional input with no default that was left out is not asked, so
`rally` outside a fight still works. The fight's ally and foe shapes use it: with no round
taking declarations the line is the maneuvers' own (`not_in_round_message`). `AnyFighter`
(`taunt`, `use ... on`) says it only to somebody in a fight.

Shared shapes:

- `Here`: the actor's own room.
- `Present`: anything the actor perceives in the room, people included. `held` and `room`
  widen it, and `me`, `self` and `here` are words it reads.
- `PersonSeen`: someone the actor can see. It wraps `world.scenes.name_search`.
- `KnownFace`: a face the actor knows. It wraps `world.scenes.known_faces`.
- `RealPerson`: the character behind a face. It wraps `world.scenes.real_person`.
- `Carried`, `ItemSeen`, `ContainerInReach` and `ItemOrRoomObject`: items and what holds them.
- `OpponentInFight` and `KnownTechnique`: a fight's opponent and a technique the actor knows.
- `NamedRow`: a model's rows, found by name.

The person shapes wrap the three person services of ADR-5403-C and never reimplement them. A
shape that one action alone needs lives beside that action, in `actions/definitions/`.

## Requirements

A **requirement** (`src/actions/inputs/requirements.py`) is something the act needs of an input
or of the actor. `check` returns nothing when it holds, else a reason and the values that fill
its template. `needs=` on an input checks the found value; `Action.needs` checks the actor.

- `HasCapability(name, minimum)`: the actor's effective capability value is at least the
  minimum. A foundational capability has six names: awareness, movement, limb use, speech,
  sight and hearing. With no authored row it reads as the innate level, so nothing is refused
  before staff author the rows. A character with no sheet (a staff avatar) holds every capability
  at its innate level, since nothing can lower it. The row is read from the catalog kept in
  memory, so a repeat check costs no query. A level the CHECK scale has no row for is refused as
  "That cannot be done now. Staff have not finished setting this up." and logged as an error,
  never a traceback (`binding._checked`). The tuning page lists the missing rows, including the
  levels a capability can be lifted to (its innate level plus its largest condition effect).
- `HasWayOfPerceiving`: the actor has sight, or any capability marked as a way of perceiving,
  once the room's lighting applies. `look` uses it.
- `HasProperty(name, minimum)`: the found thing holds a property. It reads the shared property
  reader. A property some hidden condition (`is_visible_to_others` False) can grant is one a
  holder may carry unseen (owner ruling 2026-12-16, "show all as valid"): its picker greys
  nothing, so every target is offered. Once the act is tried a miss names its reason, as any
  miss does ("Veiled is not blessed."); a hidden source never shows a level. A property no
  hidden condition can grant shows on whoever holds it, and a miss is named and greyed.
- `Open`: a container is not closed; a closed one is refused as closed ("That cannot be done
  now. Canvas Bag is closed."). `IsItem`: the value is an item or an item's game object.

Each requirement carries the shared `line` a miss is refused with: `HasCapability` and
`HasWayOfPerceiving` refuse with "You are not able to do that.", `Open` with "That cannot be done
now.", `HasProperty` and `IsItem` with "That is not a valid target.". The reason, when there is
one, follows the line.

The web picker lists an entry that fails a requirement greyed out with its reason, unless the
reason would show what the actor may not see (`greys` says False); then the entry reads as any
other and the attempt is refused in the shared line.

## Forms

A `Form(pattern, ActionClass, sub_verb=...)` places inputs in a typed line of four parts: the
verb with an optional sub-verb, the head, the clauses, then switches and `name=value` options.

- `<input>` places an input by its name in `Action.inputs`. Bare words are literal; a word
  written against an input (`<owner>'s <item>`) is glued and ends that input's text.
- `[with <weapon>]` is a clause. Clauses are optional and may come in any order. `name=<input>`
  without brackets is a clause the line must give; left out, the line is refused with the usage.
- A clause word that ends in `=` (`[pull=<pull>]`) is written against its value, which runs to
  the next clause word and so may hold spaces.
- A `Flag` is a switch (`cast/openly`). A `Choice` or `Number` the pattern does not place is
  typed `name=value` anywhere in the line, or before the words of a head `Text`, and the usage
  line prints it where it is read.
- A `Text` is placed one of two ways. Last in the head, it takes the rest of the line as typed
  and the form has no clauses, or only named ones that end it. Or in a **named free text**
  clause (`[note=<note>]`, `reason=`, `description=`). It runs to the next `name=` word of the
  form or the end of the line and keeps its spacing. Every clause of that form is then a
  `name=` word, so nothing a person writes in a sentence can cut the text short.
- `sub_verb` is a word after the verb (`org invite ...`) or a switch of it (`market/finish`).
- `verb` names an alias of the command that has forms of its own (`identify` and `sense` of
  `study`). A line typed under that alias reads only the forms that name it, and is shown only
  their usage; any other verb never reads them. `sets` presets inputs as if typed
  (`sets=(("purpose", "mood"),)`), so a preset is found and checked by the input's own shape and
  a name that is not there is refused with the same shared line `study` gives.
- Typed words are plain words. No clause word, switch, option or sub-verb holds an underscore
  (`there=`, `/noabout`), and no input is named for a column or a number. An input that must
  keep a structured name carries a `label`, the word refusals and usage lines print, and a
  client's older key is `sent_as(old, kind)`.

**The one pick rule** (`parse_line`): forms are tried in order. A form is taken once its words
match and its deciding input resolves, and its refusals are final from then on. The deciding
input is the head input the action declares first, not the leftmost typed, so
`<item> on <owner>` is decided by the owner. With none taken, the refusal comes from the last
form whose words matched; with no form matching, the player sees the generated usage lines.
Where a clause word appears more than once, each split is tried from the left and the first
whose deciding input resolves is kept.

**A bare line** (nothing typed after the verb) reads a form only when the form says so. A head
input may be left out only when it is a `Text` (the action's own prompt, `Say what?`) or a
`Target` with a `default`; an input that is merely `optional` is optional for the web, which sends
one of several alternatives (`study` takes a target or an opponent), so a bare `study` reads no
form and is shown the usage lines. A command that means a bare line (`look`, `glance`, `invoke`)
declares `Form("", Action)`, and the usage prints it. A bare line also needs every clause whose
input the action requires (`thread imbue`), as the usage line prints it without brackets.
`EveryBareCommandAnswersWithItsUsageOrAStateRefusal` types the bare key of every forms command.

**Finding by name and the numbered list** (`_pick`): a typed name finds the rows called exactly
that (any case), else the rows with a name it starts, else the rows with a name that has a word it
starts (`best_named`; `get coin` finds "Brass Coin"). A fight's opponents and allies and the
target of a scene cast are found this way too, so `combat mark thug` finds "Wharf Thug" and
`cast ... at bram` finds Bram Holloway; a person answers only to the names that reach them for the
one typing (`names_reaching`), and a face of the scene that nobody here wears now answers only to
its whole name. One match is taken. Several
are refused with the numbered list, `More than one match for 'flame' (please narrow target):`
and a line ` 2-flame` for each match, numbered 1 to N across all of them. `2-flame` (or
Evennia's `flame-2`) binds the second row printed. Only what `named` returns is counted, so a
concealed person is never in the list, and staff and GM characters keep the search exemption
they had. Several visible matches keep this list on every command; no command builds its own.
Each line prints `Shape.label(row)`, which is `label_of` unless a shape overrides it. A row about a
person (a character sheet, a fight's participant) is labelled by the face worn, never by its
`str`, which would print "Sheet for <real name>" for a masked person; `ActiveAlly`, `AnyFighter`
and the Sineater's `SinnerWaiting` say so in their own `label`.

**Usage lines** are generated: the key with its flags as switches, the sub-verb, the head, the
clauses, then the options. An input the line must give is not in brackets. An option is left off a
form's line when a longer form of the same action, verb and sub-verb places every input this form
places and writes that option as a word (`feel <mood> because <reason>` prints no `[depth=<depth>]`,
because `feel <mood> depth <depth> because <reason>` words it; `_shown_options` in
`commands/syntax/usage.py`, #5614). A command that sets a state shows that state when typed with no
argument, and its docstring says what the command does in a player's words without spelling out the
typed lines, which the usage lines already give (owner rulings, 2026-12-21). A command's help text
is its docstring word for word with its `Usage:` block removed. Evennia reads `|m` and `|h` in any
text it sends as colour codes, so a usage line (`<very_low|low|medium>`) and a refusal the parser
raises go to the player with each `|` doubled (`on_screen`, `CommandError(plain=True)`); the
structured `command_error` frame and the web help page keep the line as written.

## Refusals

All shared lines are in `src/actions/errors.py`; an action names a situation by raising one,
never with a line of its own.

| Constant | Line | When |
|---|---|---|
| `NOT_FOUND_TEMPLATE` / `not_found(typed)` | `'<typed>' not found.` | a name or id finds nothing the rule allows; quotes only what was typed, or the label the web picker showed, never a name the server looked up |
| `TARGET_MISSING_MESSAGE` | Choose a target first. | a target was left out |
| `TARGET_INVALID_MESSAGE` | That is not a valid target. | a found thing the act cannot use |
| `TARGET_UNAVAILABLE_MESSAGE` | That cannot be done now. | the state of things refuses the act; a reason follows |
| `NOT_ABLE_MESSAGE` | You are not able to do that. | the actor lacks a capability or holds it too low; a reason follows |
| `NOT_IN_ROOM_MESSAGE` | You must be in a room to do that. | the actor has no room |

A character who is not in the scene or fight, and a thing out of sight, read "not found." too.
A thing the actor cannot see or reach reads "not found." and one that is seen but ineligible
reads "not a valid target.". A missing state (no vote open, no domain run) is "That cannot be
done now." plus a reason, never "Choose a target first.", which is only for a target left out.

Each `RefusalReason` member has one template in `REASON_TEMPLATES`. They fall in five groups:

- `COOLDOWN`, `SPENT_THIS_TURN`, `CLOSED`, `LACKS_PROPERTY` and `PROPERTY_BELOW`. An act tried again
  too soon is "That cannot be done now." with `COOLDOWN` ("<act> is still on cooldown for <N>
  seconds.", N rounded up; `cooldown_refusal(name, seconds_left)`). An act limited to one try a
  turn has no clock to count, so it reads `SPENT_THIS_TURN` ("<act> has already been tried this
  turn.", `spent_this_turn_refusal(name)`). A client that names a thing by id is refused with
  `not_found_by_id(sent)`, which quotes the id it sent.
- `NEEDS_CAPABILITY`, for a capability that has no line of its own.
- The state reasons (`NO_SCENE`, `NO_SHIP`, `NO_CROWN_VOTE`, `NO_DOMAIN` and the rest).
- One reason for each foundational capability. Each names the lack and never a number:
  "Moving needs mobility.", "Handling things needs working hands.", "Speaking needs a
  voice.", "Looking needs sight.", "Following speech needs hearing." and "Doing that needs
  awareness."
- `MISSION_ALREADY_HELD`, for a research lead whose mission the character has held: "That is not
  a valid target. You have already been on <mission>." (#5710).

A new reason is a new member and its template, never a line at the raise site.

**A not-found line may list the choices (#5614, owner ruling 2026-12-21).** A shape that sets
`lists_choices` (a field on `NamedRow`, False on every other shape) answers a typed name that
finds nothing with the shared line and the `CHOICES` reason: "'adhfskhfa' not found. Choices:
Angry, Content, and Seething." The names are the labels of what the shape's `offered` returns,
in its order. `InputRefused.line` is still the bare not-found line, so the rule that picks a
form reads it as before. Today only the feel command's mood sets it. Turn it on only for a
short list every player may read: the line prints the whole list, so a shape whose rows depend
on what the actor knows, or one with hundreds of rows, stays off until a rule for long lists
is ruled. A thing named by id (the web) never gets the list.

When a command has forms `<name>` and `<name> because <text>`, the refusal for an unknown name
comes from the last form whose words matched. Order such forms shortest first, so that form is
the one that split the name from the rest and the line quotes the name alone (`CmdFeel`).

An `InputRefused(line, reason, values)` has a `user_message` of the line followed by the
reason's template filled from `values`, which hold only what the actor can see. An action that
refuses for a state returns `cannot_now(reason, **values)` from
`actions/definitions/state_refusals.py`, the failed `ActionResult` of the "cannot be done now"
line and that reason. `property_refusal` words a property below its level once for the picker,
the typed refusal and a challenge's prerequisite.

## The web contract

An input has a name a player types, and the web may send it under another key. Nothing the web
sends changes.

- `kwarg_for_web` is the key the web sends one input under. Left None, a shaped input is sent as
  `<name>_<suffix>` for each of its shape's `web_suffixes` (`recipient_persona_id`), and an
  option as `<name>`.
- `sent_as(old, kind)` gives a `Choice`, `Number`, `Text` or `Flag` the plain word a player
  types, while a client still sends `old`. The old key is read when the input's own is blank,
  and the bound value is also written under `old`, so a body that reads `old` is unchanged.
- `text_keys` are other keys a client sends the value under; `bind_inputs` reads the first one
  sent when the input's own name is blank.
- `id_keys` are other keys a client sends the row's own number under. Each is read as
  `<name>_<suffix>` is. Listing the input's own name (`id_keys=("target",)`) reads a bare number
  sent under it as that number, not as typed digits: `look`, `challenge` and `declare_standing`
  do, for a tab opened before the deploy.
- `object_id_keys` are keys under which a client sends the number of the thing's game object (the
  wardrobe sends `target_id`). Each is read as that object and found as the item or person it is.
- `wire` is a callable from the bound value to the keys it is also written under
  (`IdUnder("opponent_id")`, `KeyUnder(key)`), applied once after binding, so an action never
  reads its inputs a second time.
- `label` is the word a refusal and a usage line call an input when its name is not the word a
  player types.
- The web sends an optional `labels` dict, web key to the label the picker showed. A not-found
  line quotes it only back to the client that sent it. For an action that declares inputs the
  early "You can't see them from here." refusal steps aside, so a concealed id and an unknown id
  both read `'<label>' not found.` and the line never says which.

`target_resolution.web_action_kwargs` runs first on a web dispatch only for an action that
declares no inputs (ADR-5403-F). For an action that declares inputs, `bind_inputs` does that
work through the shapes, and `web_action_kwargs`, the `ref.target_object_id` and
`ref.target_persona_id` pre-checks are skipped
(`player_interface._web_dispatch_kwargs`).

## Suppressions

`# noqa: COMMAND_FORMS - <reason>` on a command's class line. The reason is required. "No
action" alone is not one: a listing gets a thin listing action (`Form("", ListXAction)`), and a
family with five or fewer service-calling sub-verbs gets a thin action per sub-verb. These
stay, with the reason each carries:

- **Account commands, no acting character** (`conversion`, `seance`, `wedding`, `page`,
  `channel`, `CmdAccounts`): they answer for the account before or without any character, so
  there is no actor for an action to run as. The account commands in `commands/account/`
  (`account`, `roster`, `petition`, `@ic`, `@characters`, `sheet`, `prompt reply`, `@reboot`)
  do declare forms: see "Account commands" below.
- **`CmdExit`**: an exit's command takes no typed input; the exit it belongs to is the target.
- **`CmdNoMatch`**: the system command that answers a line no command matched, so there is no
  line of its own to read.
- **`accept` and `decline`** (`consent.py`): the offer keyword names a handler another module
  registered, and each handler reads the rest of the line. They are a router, not a command with
  inputs.
- **`apply`** (`set_off.py`): the action it runs is chosen at run time from the actions listed
  for the named object and capability, so no form can name one action.
- **Evennia's builder grammar** (`CmdDesc`, `CmdName`, `CmdSetHome`, `CmdSetAttribute`,
  `CmdDig`, `CmdOpen`, `CmdLink`, `CmdUnlink`, `CmdSetHelp`): staff commands on Evennia's own
  lhs/rhs parser that write through Arx services; every behaviour in `commands/CLAUDE.md` is
  kept.

## Account commands

An account command in `commands/account/` subclasses `AccountFormCommand`
(`commands/account/base.py`). It declares forms like any other command, so its line is read by
the same rules and `help` prints the generated usage lines. The form's action runs
account-authorized, `run(actor=None, account=<the account>)`, with the object the line was typed
at as `viewer` and the session; those come from the command, never a client, and these actions
(`actions/definitions/account_commands.py`, `sheet_commands.py`) are not in the registry, so the
web never dispatches them. `petition` and `roster` read `status` as a sub-verb, `account email
<address>` as another; `sheet/<section>` is one form per section switch with the section preset.
`prompt reply` is typed `prompt reply key=<prompt> answer=<answer>`: two free-text inputs cannot
sit side by side in a head, so each takes a named clause.

## `story`, `gm technique` and `mission`

Each sub-verb reads its line through a form and reaches an action that holds the permission
check and calls the same services as before: `actions/definitions/story_commands.py`,
`gm_technique.py` and `mission_commands.py`, all on `CommandLinesAction`
(`command_lines.py`), whose `perform()` returns the lines the player is told and whose
`CommandError` is the refusal. Typed words that changed so every form could be read:

- `story signoff <beat>=<subject>` with `/withdraw` (it was `signoff <beat> <subject> [withdraw]`),
  and a subject kind is `kind=<kind> subject=<text>` (`story protect 3 add kind=npc_fate
  subject=Ysmay`, `story clearance request kind=personal_jeopardy subject=Ysmay scope=harm`).
- `story clearance resolve <id> grant` and `deny` are two forms, and `story clearance list pending`
  and `story crossover list pending` are forms of their own.
- `gm technique set` words: `effect=`, `category=`, `anima=` and `pool=` (they were
  `effect_type=`, `action_category=`, `anima_cost=` and `consequence_pool=`; no typed word holds
  an underscore).
- `mission` reads a mission and an invite by the number the journal prints, an option by the
  number `mission beat` prints (`mission resolve 12 option=1 invoke=Ombrin line=A hush falls`,
  `mission invite Ysmay to 12`, `mission tale 12=<words>`, `mission report 12 style=humble`).

## Tests

The journeys that type commands are listed in `docs/testing/journeys.md`. The properties live in
`src/integration_tests/fuzz/`: `test_command_parsing.py` (a usage line is read the way it is
printed, the one pick rule) and `test_input_shape_properties.py` (concealed ids read like unknown
ids, refusals speak in typed words, no typed word holds an underscore). The linter's own tests
are `tools/tests/test_lint_command_forms.py`.
