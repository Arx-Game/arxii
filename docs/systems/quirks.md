# Quirks System (#5381)

A character's likes and hang-ups, written by the player in their own words, and the rule
that says who can see a like, a hang-up or a goal.

**Source:** `src/world/quirks/`, and `src/world/secrets/entry_visibility.py` for the
visibility rule goals share.
**API Base:** `/api/quirks/`

A quirk never calls for a check of its own. A player says that a check they are already
making is about one of their quirks. That tag, its record and the crashout arrive with the
check context (step 3 of #5381) and are not built yet: today a quirk is written, changed,
shown and found.

Reveries are built as a store and nothing spends or pays one on a roll yet. A character
holds reveries, earns one from written progress on a goal, and the lift a reverie buys is a
keyword on `perform_check` that no caller passes (see "Reveries" below and
`docs/systems/checks.md`, "Outcome tiers and the lift").

---

## Enums and numbers (constants.py)

```python
from world.quirks.constants import QuirkKind, QuirkStatus, EntryKind
# QuirkKind: LIKE ("like"), HANG_UP ("hang_up", shown "Hang-up")
# QuirkStatus: ACTIVE, INACTIVE, HIDDEN
# EntryKind: LIKE, HANG_UP, GOAL  (a row's kind where the three share one column: the
#            sheet's "known for" list, and the source of a reverie earning)
```

| Constant | Value | Meaning |
|---|---|---|
| `QUIRK_NAME_MAX_LENGTH` | 200 | The longest name, on the model, in the API and in a draft. |
| `DRAFT_QUIRKS_KEY` | `"quirks"` | The key a character creation draft holds its quirks under. |
| `DEFAULT_REVERIE_HELD_LIMIT` | 7 | The default of `QuirkConfig.reverie_held_limit`. |
| `DEFAULT_REVERIES_PER_WEEK` | 1 | The default of each source's weekly count on `QuirkConfig`. |

The negative quirk is a Hang-up. It is never called a "struggle": #5357 owns that word for
breaking free of a condition.

---

## Models

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `Quirk` | One like or hang-up a character holds | `character` (CharacterSheet), `kind`, `name`, `description`, `status`, `created_at`, `updated_at`, and the four visibility columns below |

A quirk has no point value. Quirks are read off the sheet through
`CharacterSheet.quirk_rows`, a cached list a quirk's own save or delete clears (ADR-0278),
as `goal_rows` is for goals.

### Who can see an entry: `VisibleEntry`

A like, a hang-up and a goal are each an *entry*. `Quirk` and `CharacterGoal` both take four
columns from one abstract base, `world.secrets.entry_visibility.VisibleEntry`, so the two
cannot drift in shape:

| Column | Values | Meaning |
|---|---|---|
| `visibility` | `EntryVisibility`: `private`, `public` | A private entry is the player's and staff's. |
| `is_shareable` | bool | A private entry the character shares with chosen others. A flag only: the sharing itself is #4113 and is not built. |
| `public_reach` | `PublicReach`: `rumor`, `well_known`, blank while private | A rumor is found by digging. A well known entry shows on the sheet. |
| `rumor_secret` | FK to `Secret`, nullable, SET_NULL | The secret another character learns to see a rumor. |

A check constraint on each table (`quirk_visibility_shape`, `charactergoal_visibility_shape`)
holds the three shapes: private (no reach, no secret), well known (no secret, not
shareable) and rumor (not shareable). `visibility` is readable from `public_reach` (blank
means private); both are stored because the approved spec lists both, and the constraint
keeps them in step.

`PublicReach` is not the glossary's Reach (`SecretGossip.area`, how far a rumor has
climbed). Legendary, a third public kind above well known, is ruled and not built.

---

## The visibility rule (`world/secrets/entry_visibility.py`)

| Function | Purpose |
|---|---|
| `clean_visibility_choice(data)` | The four keys (`visibility`, `is_shareable`, `public_reach`, `secret_level`) as one checked `VisibilityChoice`. Used by the API, telnet, a draft's save and finalize. Raises `EntryVisibilityError`. |
| `set_entry_visibility(entry, choice)` | The one writer of the four columns. Saves the entry and keeps its rumor's secret in step. |
| `sync_rumor_secret(entry)` | Rewrites the rumor's text after the entry was edited. |
| `retire_entry_secret(entry)` | Lets go of the secret before the entry itself is deleted. |
| `release_rumor_secret(secret)` | Deletes a let-go secret unless something else stands on it. |
| `entries_shown_to_others(entries, viewer_sheet=)` | The one read rule for a viewer who is neither the entry's player nor staff. |
| `rumor_levels(entries)` / `visibility_keys_of(entry, levels)` | A rumor's level for a list, in one query, and the four keys as the API sends them. |
| `compose_rumor_content(subject, name, description)` | The rumor's text: `"<character's name>: <entry name>. <description>"`. |

### A rumor is a Secret

Making an entry a rumor authors a `Secret` about the character (`author_secret`), with
provenance `SecretProvenance.PERSONAL_ENTRY`, at the `SecretLevel` the player chose
(Uncommon Knowledge when they name none; owner ruling 2026-12-05). The four level names are
the secrets system's own. `PERSONAL_ENTRY` is exempt from the rule that caps a player
flavor secret at level 1, as `ACCUSATION` is, because the owner ruled that the player picks
the level. It names no victim and no archetype, so exposing it moves no reputation.

Only a level 1 rumor is gossiped. It gets a `SecretGossip` row at the character's current
area with `PLAYER_RUMOR_SEED_HEAT` (5, the number a Whispers line from character creation
uses) through `world.secrets.gossip.seed_gossip`, and climbs from there like any rumor. A
rumor moved above level 1 loses its gossip rows; one moved down to level 1 is seeded.

The secret is one row for as long as the entry stays a rumor: changing the level or the
words rewrites that row, so a character who learned it still knows it. From there the
ordinary secrets system applies: `gossip seek`, investigation and research can reveal it,
it can spread, and another character can hold leverage on it.

Making the entry private or well known lets go of the secret. The secrets package has no
general retirement, so `release_rumor_secret` follows the one precedent,
`clear_distinction_secret`: the secret is deleted (taking its knowledge and gossip rows)
unless a held distinction, a GM's truth, another character's leverage or a clue stands on
it, in which case it stays as a secret about the character with no entry attached.

### Who is shown an entry

| Viewer | Sees |
|---|---|
| The entry's player, and staff | Every entry, whatever its status or visibility. |
| Anyone else | An **active** well known entry. |
| Anyone else whose own character holds `SecretKnowledge` of the rumor's secret | That active rumor as well. |
| Anyone else, of a private entry | Nothing, shareable or not. |

The viewer's character is the one the viewer is on (`resolve_viewer_sheet`), since
knowledge is the character's and not the account's. An inactive or hidden entry keeps its
visibility columns and is shown to nobody else while it is not active.

---

## Reveries

A reverie is a small currency a character spends to lift the result of a roll one tier
(rulings 33 to 41). A character holds up to 7 and a new character holds none. A character
earns at most 3 in a game week: one from a like, one from a hang-up and one from written
progress on a goal. A card may raise the limit or one source's weekly count.

### Models

| Model | Holds |
|---|---|
| `ReveriePool` | `character` (one-to-one with the character sheet, sharing its key) and `held`. A character who has never earned a reverie has no row. |
| `ReverieEarning` | `character`, `game_week`, `source` (an `EntryKind`) and `count`, unique on the three. A row is written only when a reverie is paid. |
| `QuirkConfig` | One row at pk 1 with the numbers staff tune (below). `QuirkConfig.get_singleton()` returns the row, or an unsaved row of the field defaults when the database has none, and never writes. |

No column holds a weekly total. The total is only ever the sum of the three source rows
(ruling 39), so a payment can never be booked against another source.

`QuirkConfig` fields and their defaults:

| Field | Default | Read by |
|---|---|---|
| `reverie_held_limit` | 7 | `reverie_limit` |
| `like_reveries_per_week`, `hang_up_reveries_per_week`, `goal_reveries_per_week` | 1 each | `reveries_per_week` |
| `goal_completion_xp` | 10 | `world.goals.services.complete_goal` |
| `crashout_fatigue` | 10 | Nothing yet: the crashout is step 5 of #5381. |
| `crashout_dismay` | 2 | Nothing yet: step 5. |
| `dismay_condition` | empty | Nothing yet: step 5. A `ConditionTemplate`, set by staff. |
| `tagged_check_first_xp` | 1 | Nothing yet: the nomination award is a later step. |

### Services (services.py)

| Function | Purpose |
|---|---|
| `reveries_held(sheet) -> int` | How many the character holds; 0 with no pool row. Reading creates nothing. |
| `reverie_limit(sheet) -> int` | `QuirkConfig.reverie_held_limit` plus the `reverie/held_limit` lever, never below 0. |
| `reveries_per_week(sheet, source) -> int` | The source's `QuirkConfig` count plus that source's own lever, never below 0. |
| `earn_reverie(sheet, source) -> bool` | Pays one reverie from `source` (an `EntryKind`) when one is owed. True when one was paid. |
| `spend_reverie(sheet) -> bool` | Takes one reverie. False when the character holds none; the count never goes below 0. |

`earn_reverie` pays only when the source still has count left this game week AND the
character holds fewer than the limit. A refusal writes nothing. While the pool is full the
source's week row is left as it was, so the source stays open, and its next earning pays once
the character holds fewer than the limit (ruling 41, call 108). A limit that drops below
what a character holds takes nothing away. Both writers lock the character sheet's row, read
the counts from the database and write whole values.

The caller decides that something was earned. Today one caller exists:
`world.goals.services.log_goal_progress` asks for the goal source's reverie when an entry
names a goal. Paying a like or a hang-up on a tagged check that succeeds is step 3.

### Levers

Four targets in the `reverie` category (`world/mechanics/constants.py`, registered in
`LEVER_TARGETS`), each read through `lever_total` and 0 until staff author its target:

| Category / target | Reader | Effect |
|---|---|---|
| `reverie` / `held_limit` | `reverie_limit` | Adds to the 7 a character may hold |
| `reverie` / `likes_per_week` | `reveries_per_week` | Adds to the 1 a week from likes |
| `reverie` / `hang_ups_per_week` | `reveries_per_week` | Adds to the 1 a week from hang-ups |
| `reverie` / `goals_per_week` | `reveries_per_week` | Adds to the 1 a week from goals |

There is no lever for a weekly total. The words a player reads for each lever are in
`world/mechanics/levers.py` and are placeholders the owner has not ruled on.

---

## Service Functions (services.py)

| Function | Purpose |
|---|---|
| `create_quirk(character=, kind=, name=, description=, visibility=)` | A new quirk, active, private unless told otherwise. |
| `update_quirk(quirk, name=, description=, status=, visibility=)` | Changes a quirk in place; an argument left `None` keeps what it has. An edit rewrites a rumor. |
| `delete_quirk(quirk)` | Deletes a quirk with no record on it and lets go of its secret. |
| `entry_has_record(entry)` | Whether a quirk or a goal has activity on it. A goal's record is its written progress and its draws on a check. A quirk has none until the check context is built, which adds its own test here. |
| `clean_quirk_name` / `clean_quirk_kind` / `clean_quirk_visibility` | The checks play and a draft's save share. |

A player adds and changes quirks with no limit on how many or how often (ruling 14). An
entry with a record is never deleted. Its player makes it inactive or hides it, and a later
player of the character can take it up again (ruling 15, call 90). `QuirkError` (types.py)
is the user-safe exception. A response carries its `user_message` and never `str(exc)`.

---

## API Endpoints

Every endpoint requires authentication and the `X-Character-ID` header. The server checks
the header against the account's own roster tenures, as the goals endpoints do.

| Method | Path | Does |
|---|---|---|
| GET | `/api/quirks/my-quirks/` | `{"quirks": [...]}`: every quirk the character holds, hidden ones included. `?kind=` and `?status=` narrow it. |
| POST | `/api/quirks/my-quirks/` | Writes a quirk. Body: `kind`, `name`, `description` (optional) and the four visibility fields (optional). 201 with the row. |
| PATCH | `/api/quirks/my-quirks/{id}/` | Changes one quirk: any of `name`, `description`, `status` and the visibility fields. 200 with the row. |
| DELETE | `/api/quirks/my-quirks/{id}/` | Deletes one quirk with no record. 204. |

A row is `id, kind, name, description, status, visibility, is_shareable, public_reach,
secret_level, created_at, updated_at`. `secret_level` is the rumor's `SecretLevel` value (1
to 4) and null for anything but a rumor that has its secret. A request that sends none of
the four visibility fields keeps the visibility the quirk has; one that sends any is read
as the whole choice. A refusal is 400 with `detail`; another character's quirk is "No such
like or hang-up found."

The goals update (`POST /api/goals/my-goals/update/`) takes the same four fields on each
row, and a goal row carries them (see `docs/systems/goals.md`).

| Method | Path | Does |
|---|---|---|
| GET | `/api/quirks/reveries/` | `{"held": 2, "limit": 7}` for the active character: what a roll's set-up shows beside its reverie checkbox. Reading creates no row. |

### The sheet

`GET /api/character-sheets/{id}/` carries three keys for these:

- `goals` and `quirks`: the owner's and staff's full lists, each row with the four
  visibility fields. Empty for anyone else.
- `known_for`: what anyone else may read, one list of likes, then hang-ups, then goals. A
  row is `entry_kind` (`like`, `hang_up` or `goal`), `id`, `name` (a goal's title),
  `description` and `public_reach` (`well_known` or `rumor`). Empty for the owner and
  staff, and empty under a mask or a hidden alt, where it would name the character behind
  the face.

### Character creation

A draft holds its likes and hang-ups under `draft_data.quirks`, each
`{kind, name, description, visibility, is_shareable, public_reach, secret_level}`, and each
draft goal carries the same four visibility keys. The draft's save runs the checks play
runs. Finalize (`_write_entry_visibility`) writes the `Quirk` rows and sets each public
goal's visibility once the character stands in its start room, so a level 1 rumor is seeded
with gossip there. The waiting sheet shows the same rows and lists each rumor among the
character's own secrets.

---

## Actions & Telnet

Three registry actions wrap the services (`actions/definitions/quirks.py`): `create_quirk`,
`update_quirk` and `delete_quirk`. The web `QuirkViewSet` and telnet `CmdQuirk` both run
them. They are off-scene acts (`OFFSCREEN_ACT_KEYS`), so the off-scene gate applies to them
as it does to the goal actions.

`quirk` (`commands/quirks.py`) lists both kinds; typed as `like` or `hangup` it acts on that
kind. A quirk is named by its kind and its number in the list (`like:1`, `hangup:2`), and a
hidden quirk keeps its number.

```
like add name=<text> [description=<text>]
like set <n> [name=<text>] [description=<text>]
like drop <n>
like inactive <n> | like hide <n> | like active <n>
like private <n> [shareable] | like rumor <n> [level=<1-4>] | like wellknown <n>
like list all
```

`goal private|rumor|wellknown <goal>` does the same for one goal.

---

## Tests

- `world/quirks/tests/` covers the services, the endpoints and the draft. It runs on the
  SQLite tier. `test_reveries.py` covers the pool, the three sources, the settings row,
  the levers and the reveries endpoint.
- `integration_tests/fuzz/test_reverie_properties.py`: over any run of earnings, spends and
  new game weeks a character never holds more than the limit and no source pays more in a
  week than it allows; a lift of n moves a result up exactly n tiers and stops at the top.
- `integration_tests/fuzz/test_entry_visibility_properties.py`: whatever a character holds,
  another viewer's sheet carries exactly the entries the rules allow and no text of any
  other.
- `integration_tests/test_likes_hang_ups_and_rumors_journeys.py`: a like and a hang-up
  written and one made a rumor; another character learns the rumor by gossip and then reads
  it on the sheet; the telnet verbs; a goal's visibility.
- `world/character_creation/tests/test_waiting_sheet_parity.py`: a draft with quirks and
  rumors is approved, and the waiting sheet equals the in-game sheet.

## Admin

`QuirkAdmin` lists and searches quirks. The four visibility columns are read-only there and
on `CharacterGoalAdmin`, because a rumor's secret has to be made or let go of with them.

`QuirkConfigAdmin` edits the one settings row; it can be added once and never deleted.
`ReveriePoolAdmin` lists what each character holds. `ReverieEarningAdmin` is read-only: the
rows are the record `earn_reverie` keeps.
