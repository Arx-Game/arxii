# Goals System

A character's goals, each with a title, a description and goal points; written progress
against one goal; a bonus on a check from one goal; and a monthly award for completing one.

**Source:** `src/world/goals/`
**API Base:** `/api/goals/`

Goal domains are gone (#5381). A goal is the player's own text and nothing else groups it.
Short term and long term are gone too (the owner's ruling of 2026-12-06: "I don't think we
need to distinguish between short term or long term. What is important is players being able
to write about them, and also add updates and notes about these little attempts."). A
character's goals are one list, each with its own number.

---

## Enums and numbers (constants.py)

```python
from world.goals.constants import GoalStatus
# GoalStatus: ACTIVE, INACTIVE, COMPLETED, FAILED, ABANDONED
```

| Constant | Value | Meaning |
|---|---|---|
| `DEFAULT_GOAL_POINTS` | 30 | The goal points a character may place, before any card. |
| `DEFAULT_GOAL_POINT_LIMIT` | 30 | The most one goal may hold, before any card. |
| `MIN_ACTIVE_GOAL_POINTS` | 1 | An active goal holds at least this many points. |
| `GOAL_TITLE_MAX_LENGTH` | 200 | The longest title, on the model, in the API and in a draft. |
| `GOAL_COMPLETION_XP_MESSAGE` | the owner's line | "You completed a goal for the month. Hurray! {xp} xp awarded.", with the amount paid in the place of `{xp}`. |
| `GOAL_LOG_XP` | `[1, 1, 1]` | XP for the first three journal entries of a game week, whatever each is about. |
| `GOAL_LOG_XP_DESCRIPTION` | "Goal progress: {title}" | The XP record's line for a paid entry that names a goal. |
| `JOURNAL_ENTRY_XP_DESCRIPTION` | "Journal entry: {title}" | The XP record's line for a paid entry that names no goal (a reflection, or an entry about a like or a struggle). It names nothing, because staff read the XP record. |
| `DEFAULT_APPLICATIONS_PER_DAY` | 1 | Rolls a day that may be made with a goal's bonus, before any card. |
| `EDITABLE_GOAL_STATUSES` | active, inactive | The statuses a player's edit may reach. |

The XP for the first goal completed in a calendar month is `QuirkConfig.goal_completion_xp`
(10 by default, `world/quirks/models.py`), a setting staff can change.

---

## Types (types.py)

- `GoalInputData` (TypedDict): one active goal in a save. `id` (optional; names a goal the
  character already holds), `title`, `description` (optional), `points`,
  and the four optional visibility keys (`visibility`, `is_shareable`, `public_reach`,
  `secret_level`; #5381).
- `GoalPointRules` (dataclass): `total` and `limit`, the two numbers a set of goals is
  checked against.
- `GoalCompletion` (dataclass): `goal` and `xp_awarded`.
- `GoalError`: the user-safe exception of every goal write. It is built by its class methods
  (`over_total`, `over_limit`, `under_minimum`, `title_required`, `unknown_goal`,
  `not_active`, `from_visibility`) and carries `user_message`; responses surface that, never `str(exc)`.

---

## Models

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `CharacterGoal` | One goal a character holds | `character` (CharacterSheet), `title`, `description`, `ordinal` (the goal's number, unique for its character), `points`, `status`, `completed_at`, `updated_at`, and the four visibility columns of `VisibleEntry` (`visibility`, `is_shareable`, `public_reach`, `rumor_secret`) |
| `GoalJournal` | A journal entry, which awards XP. It is about one goal, or about a like or a struggle (linked from the quirks side, see "One journal" below), or about nothing | `character`, `goal` (CharacterGoal, nullable, RESTRICT: a goal with entries is never deleted), `title`, `content`, `is_public`, `xp_awarded`, `game_week`, `created_at` |
| `GoalBonusUsage` | How many goal bonuses a character has used on one server date; what the day's budget is counted from | `character` (CharacterSheet, one-to-one, the row's key), `day`, `used` |

`GoalRevision` (the once-a-week limit) and `GoalInstance` (an unfinished link to a roll) were
removed by #5381, and so was `CharacterGoal.horizon` with `GoalHorizon` (migrations 0130 to
0132: the old unique constraint dropped, each character's goals renumbered 1..n with the
short term goals first, then the column removed and `goal_ordinal_unique_per_character`
added).

An active goal holds at least `MIN_ACTIVE_GOAL_POINTS` (1) point, and the table says so
(`goal_active_holds_points`, migration 0140, after 0138 made any active goal under the
minimum inactive). A goal with journal entries is never deleted: `GoalJournal.goal` is
RESTRICT, and `set_character_goals` makes such a goal inactive instead. Deleting a
character takes the goal and its entries together.

Who can see a goal is the goal's own (#5381, which replaced #4106's "never public";
ADR-5381-D supersedes that half of ADR-0327). A goal
is private until its player makes it a rumor or well known, by the rule a like and a struggle
share: `world.secrets.entry_visibility`, described in `docs/systems/quirks.md`. On the sheet
the owner and staff read every goal in `goals`; anyone else reads the goals they may see in
`known_for`. Goals are read off the sheet through `CharacterSheet.goal_rows`, a cached list
a goal's own save or delete clears (ADR-0278). The list carries every goal with its status.

### Which goals count

Only ACTIVE goals count toward the total of goal points. An inactive, completed, failed or
abandoned goal is a record: it keeps its points and its number, and counts toward nothing.
A goal with a record on it (a journal entry or a use on a check) is never deleted by a
player's save; it is made inactive, and naming it in a later save takes it up again. A
completed, failed or abandoned goal cannot be edited.

---

## Service Functions (services.py)

```python
from world.goals.services import (
    get_total_goal_points,     # 30 + the goal_points/total_points lever, never below 0
    get_goal_point_limit,      # 30 + the goal_points/per_goal_limit lever, never below 1
    get_goal_point_rules,      # both, as GoalPointRules
    validate_goal_points,      # the one check
    set_character_goals,
    log_goal_progress,
    complete_goal,
    get_goal_bonus,
    get_daily_application_budget,
    goal_bonuses_used_today,   # read from GoalBonusUsage; never writes
    use_goal_bonus,            # count one use under the sheet's row lock; False past the budget
    return_goal_bonus_use,     # give one back for a roll that did not happen
)
```

### The one check on goal points

`validate_goal_points(active_points, *, total, limit)` is run by every save path: play
(`set_character_goals`), the character creation draft's save, and finalize. Every active
goal holds at least 1 point and at most `limit`; together they hold at most `total`. It
raises `GoalError` naming the first rule broken. Goals that are not active are left out of
`active_points`.

A draft has no sheet, so its two numbers come from the cards approval will write:
`world.character_creation.validators.draft_goal_point_rules(draft)` reads them through
`sheet_preview.draft_lever_totals`. `total_goal_points_for(lever)` and
`goal_point_limit_for(lever)` are the arithmetic both the sheet and the draft use.

### Setting goals

`set_character_goals(*, character, goals)` sets the character's active goals, with no limit
on how often. A row with an `id` changes that goal in place (its journal entries stay with
it) and makes an inactive goal active again. A row without one is a new goal. An active goal
left out is deleted, or made inactive when it has a record. A goal keeps its number; a new
goal takes the number after the highest the character holds, records included. Goals are
returned and listed in number order.

A row that carries any of the four visibility keys sets who can see the goal
(`set_entry_visibility`, which also makes or lets go of a rumor's secret); a row that carries
none keeps the visibility its goal has, and an edit rewrites a rumor's text. A deleted goal
takes its rumor's secret with it.

### Written progress

`log_goal_progress(*, character, goal, title, content, is_public=False)` records an entry
against one goal (`goal=None` for a reflection that names none) and pays `GOAL_LOG_XP` for
the first three entries of a game week. Another character's goal is refused.

The entry's line in the XP record is "Goal progress: <title>" when it names a goal and
"Journal entry: <title>" when it names none.

An entry that names a goal also asks `world.quirks.services.earn_reverie` for the goal
source's reverie (#5381 ruling 38). The week's first such entry pays one. An entry written
while the character holds their limit uses nothing up, so a later entry that week pays once
they hold fewer (ruling 41). A reflection that names no goal earns none. See
`docs/systems/quirks.md`, "Reveries".

### One journal

A player writes about a like or a struggle as they write about a goal (the owner's ruling
of 2026-12-06). There is one journal and one XP path, and both are here: an entry about a
quirk is a `GoalJournal` row written by `log_goal_progress` with `goal=None`, so it counts
against the same weekly cap as goal entries and earns no reverie. Which quirk it is about is
a `QuirkJournalLink` row in `world/quirks`, pointing at the entry; this package names no
quirk and imports nothing from quirks for it (ADR-5381-K). The writer is
`world.quirks.services.log_quirk_entry`, and `docs/systems/quirks.md`, "Journal entries
about a quirk", has the rest. An entry is about at most one thing: a goal, or a quirk, or
nothing.

### Completing a goal

`complete_goal(goal)` marks an active goal completed. No GM signs off. The first goal a
character completes in a calendar month of real time pays `QuirkConfig.goal_completion_xp`
(10 by default) through `award_xp`; later completions that month pay none. The month's first is read from
`completed_at` on the character's other goals, and a completed goal can be neither edited
nor deleted, so a month pays once. Completing a goal also kindles the character (#5618, `magic.md` "Clear moments").

### The bonus on a check

`get_goal_bonus(goal)` is that one goal's points, plus the `goal_points/flat_bonus` lever,
then scaled by the `goal_percent/all` lever, as a whole percent of a rank. The roll adds that
percent of a rank at the character's own level (`own_level_points`, #6099), so 30 points on one
goal is 30 percent of a rank at every level. Goals are never added
together, and a goal that is not active gives nothing.

A player gets the bonus by saying a roll is about the goal, through the check context
(`world.quirks.check_context.open_check_context`, see `docs/systems/quirks.md`). The day's
budget is `get_daily_application_budget`: 1 plus the `goal_points/applications_per_day`
lever, one budget for the character across all goals. Past the budget the tag still counts
and the bonus is 0.

The budget is counted from use (the owner's ruling of 2026-12-06, ADR-5381-J): a bonus is
used when a check is rolled with it, whether or not anything of the roll is stored.
`use_goal_bonus(sheet)` counts one use on the character's `GoalBonusUsage` row and answers
False when the day's budget is already used. It reads and writes under the character
sheet's row lock, in the roll's own transaction, so two rolls at once cannot both pass.
`goal_bonuses_used_today(sheet)` reads the count and `return_goal_bonus_use(sheet)` gives
one back for a roll that was stopped before it was made. The row holds the character, a
server date and a count: no goal, no roll, no scene and no time of day, so it keeps
nothing of the role-play. A row for an earlier date reads as none used today, so no task
resets it. The day is the server date (`timezone.now().date()`).

`GoalApplication` and `apply_goal`, the earlier ledger that nothing called, were removed
by #5381: `TaggedCheck` is the record of a goal used on a stored check (ADR-5381-A), and a
goal with one is never deleted. The budget is not counted from `TaggedCheck`.

### Levers

Staff author these `ModifierTarget` rows; the code reads each by name through
`world.mechanics.levers.lever_total`, and a row that is not authored reads as 0. The names
are constants in `world/mechanics/constants.py`.

| Category / target | Read by | Effect |
|---|---|---|
| `goal_points` / `total_points` | `get_total_goal_points` | Adds to the 30 goal points |
| `goal_points` / `per_goal_limit` | `get_goal_point_limit` | Adds to the 30 one goal may hold |
| `goal_points` / `flat_bonus` | `get_goal_bonus` | Adds to the percent of the goal named on a check |
| `goal_points` / `applications_per_day` | `get_daily_application_budget` | Adds rolls a day that may be made with the bonus |
| `goal_percent` / `all` | `get_goal_bonus` | Percent on the bonus |

The four `goal_points` targets are in `LEVER_TARGETS`, so `ensure_lever_targets` authors
them on a dev or E2E database and `lever_reading` gives the words a card's effect reads in.

---

## API Endpoints

All require the `X-Character-ID` header.

### Character Goals
- `GET /api/goals/my-goals/` - every goal with its status, and the goal point numbers
- `POST /api/goals/my-goals/update/` - set the active goals at once
- `POST /api/goals/my-goals/{id}/complete/` - mark one active goal completed

**Response (list, update and complete):**
```json
{
    "goals": [{"id": 12, "title": "Become Count", "description": "...",
               "ordinal": 1, "points": 15, "status": "active", "visibility": "private",
               "is_shareable": false, "public_reach": "", "secret_level": null,
               "completed_at": null, "updated_at": "..."}],
    "points_used": 15,
    "points_total": 30,
    "points_remaining": 15,
    "point_limit": 30
}
```

`points_used` counts active goals only. `points_total` and `point_limit` are the
character's own, after any card. The complete endpoint adds `detail` (the line the player
reads) and `xp_awarded` (10 for the month's first, else 0).

**Update request body:**
```json
{
    "goals": [
        {"id": 12, "title": "Become Count", "description": "By honest means.", "points": 15},
        {"title": "Protect my family", "points": 10,
         "visibility": "public", "public_reach": "rumor", "secret_level": 2}
    ]
}
```

The four visibility fields are optional on each row. `visibility` is `private` or `public`;
a public goal names `public_reach` (`rumor` or `well_known`); a rumor may name
`secret_level` (1 to 4, Uncommon Knowledge when absent); `is_shareable` belongs to a private
goal. A row that sends none of the four keeps the visibility its goal has.

### Journals
- `GET /api/goals/journals/` - List character's journal entries, newest first; `?goal=<id>`
  gives the entries about one goal (`GoalJournalFilterSet`). The list also carries the
  entries that name no goal, entries about a like or a struggle among them
- `POST /api/goals/journals/` - Create journal entry (awards 1 XP for the first three entries each game week)
- `GET /api/goals/journals/public/` - List public journal entries (paginated). A public
  entry about a like or a struggle is listed here too, with no quirk named. The list names
  no goal either (`PublicGoalJournalSerializer` has neither `goal` nor `goal_title`): the
  entry's text is public because its writer chose that, and the goal it is about keeps its
  own visibility. The writer's own list (`GET /api/goals/journals/`) carries both.
- Entries about a like or a struggle are written and read at `/api/quirks/journals/`
  (`docs/systems/quirks.md`)

**Create request body:** `goal` is optional and must be one of the writer's own goals.
```json
{
    "goal": 12,
    "title": "My journey to power",
    "content": "Today I made progress...",
    "is_public": false
}
```

### Character creation

A draft goal is `{title, description, points}` and the four visibility keys in
`draft_data["goals"]`, numbered from 1 in list order; finalize sets each public goal's visibility once the character stands
in its start room (`_write_entry_visibility`). The draft
serializer's save runs `validate_goal_points`; the Final Touches stage errors
(`get_goal_point_errors`) and `_build_and_create_goals` run it again, so a draft whose card
was dropped after its goals were saved cannot be submitted. The draft response carries
`goal_points: {total, limit}`.

### Staff

`PUT /api/character-sheets/{id}/staff-goals/` takes the same `goals` list and calls
`set_character_goals`; the total and the limit hold for staff too.

---

## Actions & Telnet (#1350)

Goal writes are Action-backed: the web ViewSets and the telnet command converge on
`action.run()` (ADR-0001). All three keys are offscreen acts (`OFFSCREEN_ACT_KEYS`). The
note on one use of a goal is written by a fourth action, `annotate_tagged_check`, which
lives with the quirk actions (`docs/systems/quirks.md`, "Actions & Telnet").

| Action key | Service | Notes |
|---|---|---|
| `set_character_goals` | `set_character_goals` | `goals` is the list above; an empty list drops every active goal. |
| `log_goal_progress` | `log_goal_progress`, or `world.quirks.services.log_quirk_entry` | `goal` is a `CharacterGoal` or None; `quirk` is a `Quirk` or None. A request that names both is refused: "An entry is about one thing: a goal, a like or a struggle." |
| `complete_goal` | `complete_goal` | `goal_id`; the message is the owner's line when XP was paid. |

**Telnet** - `CmdGoal` (`src/commands/goals.py`, key `goal`). A goal is named by its number,
as the list shows it: `goal set 2 points=5`, and the list prints `[2] <title> - 5 pts`.

- `goal add title=<text> points=<n> [description=<text>]`
- `goal set <goal> [title=<text>] [points=<n>] [description=<text>]`
- `goal drop <goal>`
- `goal complete <goal>`
- `goal log [goal=<goal>] title=<text> content=<text> [public]`; `like=<n>` or
  `struggle=<n>` in place of `goal=` writes the entry about that like or struggle (the two
  words are the kinds' own typed words, `EntryNames.typed_word`)
- `goal private <goal> [shareable]`, `goal rumor <goal> [level=<1-4>]`, `goal wellknown <goal>`
  (#5381): who can see one goal; the reply is the goal's line as the list prints it
- `goal record [<goal>]`: each use of one goal on a roll or a pose, newest first, or every
  use on the character's record when no goal is named; `goal note <record number>=<text>`
  writes the player's note on one use (see `docs/systems/quirks.md`, "Actions & Telnet")
- bare `goal` - the goals and the points used of the total; a goal that is not private is
  marked ("(Well known)", "(Rumor: Whispers)", "(Shareable)")

---

## Web (#3045, #5381)

- **`GoalsPanel`** (`frontend/src/goals/components/GoalsPanel.tsx`, mounted on `XpKudosPage`)
  lists every goal the active character holds in number order: "<number>. <title>"
  (`goalName`), its description, its points, and the status of one that is no longer active. The
  heading reads the points used out of the total (`points_used` / `points_total`).
  - "Edit Goals" opens on the active goals and saves the whole list through
    `POST /api/goals/my-goals/update/`. A points box takes at most `point_limit`. The
    server's refusal is shown as it is written.
  - "Complete" on an active goal calls `POST /api/goals/my-goals/{id}/complete/` and shows
    the response's `detail`.
  - "Reactivate" on an inactive goal saves the active goals with that goal added.
  - "Log Progress" writes a journal entry against one goal picked from the character's
    goals; the first active goal is picked until the player picks another.
- **Character creation** (`FinalTouchesStage.tsx`): each goal is a title, a long
  description, its points and who can see it (Private with a "Shareable" tick, or Public
  as a rumor at one of the four secret levels or well known; the controls a like has, see
  `docs/systems/quirks.md`), in one numbered list with one "Add goal" button. The Goals heading
  reads the points used out of `draft.goal_points.total`, and a points box takes at most
  `draft.goal_points.limit`. A row with no title and no description is not saved. A
  refused save shows the server's sentence under the goals.
- **Sheet** (`frontend/src/quirks/components/sheet/`, #5381): the character's own player
  has a Goals section on the private sheet, beside Likes and Struggles (`OwnEntries.tsx`).
  It is one numbered list with the points active goals use out of the total ("10 / 30").
  A goal shows its title, points, who can see it (the control Final Touches uses, saved at
  once) and its description, and opens to its record of uses with a note under each, the
  doors for what the server allows, and its journal with a form that writes an entry.
  Edit (title, description, points), Retire and Reactivate are the one save of the active
  goals (`POST /api/goals/my-goals/update/`): a goal left out is deleted when it has no
  record and no journal entry (the door then reads "Delete" and asks twice) and kept as
  inactive otherwise. Complete asks twice and shows the server's line. Goals that are no
  longer active are listed apart under "Past goals" and do not count toward the total.
  Staff and the waiting sheet read the same list with no control (`ReadOnlyEntries`), and
  another player reads a goal only in the "Known for" list, when the server sends it
  (`KnownFor.tsx`). The guidelines band (`GuidelinesBand.tsx`) no longer lists goals. See
  `docs/systems/quirks.md`, "The sheet".
- The hand-written types are in `frontend/src/goals/types.ts` (the goal ViewSets give
  drf-spectacular no response schema).
- **Journal hooks** (`frontend/src/goals/queries.ts`): `useCreateGoalJournalMutation` writes
  an entry and `useGoalJournalsQuery(characterId, goalId?)` reads the character's entries,
  or the entries about one goal (`fetchGoalJournals`, type `GoalJournalEntry[]`). The
  player's own sheet lists a goal's entries when the goal is opened, and writes one.

---

## Admin

- `CharacterGoalAdmin` - goals with their number, filterable by status, searchable by title
- `GoalJournalAdmin` - journal entries with date hierarchy
