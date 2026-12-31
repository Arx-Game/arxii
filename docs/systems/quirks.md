# Quirks System (#5381)

A character's likes and struggles, written by the player in their own words, and the rule
that says who can see a like, a struggle or a goal.

**Source:** `src/world/quirks/`, and `src/world/secrets/entry_visibility.py` for the
visibility rule goals share.
**API Base:** `/api/quirks/`

A quirk never calls for a check of its own. A player says that a check they are already
making is about one of their quirks. That tag and its record are the check context (see
"The check context" below), and a tagged roll that fails is a crashout (see "The
crashout"). What a tagged roll pays later, in the weekly run and when its act is marked,
is in "Rewards from a tagged check".

A character holds reveries, earns one from written progress on a goal and from the first
successful roll of the week about a like and about a struggle, and spends one on a roll
through the check context, which passes the lift to `perform_check` (see "Reveries" below
and `docs/systems/checks.md`, "Outcome tiers and the lift").

---

## Enums and numbers (constants.py)

```python
from world.quirks.constants import QuirkKind, QuirkStatus, EntryKind
# QuirkKind: LIKE ("like"), STRUGGLE ("struggle"); a member's label is its name for people
#            and comes from its row of names, never typed on the member
# QuirkStatus: ACTIVE, INACTIVE, HIDDEN
# EntryKind: LIKE, STRUGGLE, GOAL  (a row's kind where the three share one column: the
#            sheet's "known for" list, and the source of a reverie earning)
```

| Constant | Value | Meaning |
|---|---|---|
| `QUIRK_NAME_MAX_LENGTH` | 200 | The longest name, on the model, in the API and in a draft. |
| `DRAFT_QUIRKS_KEY` | `"quirks"` | The key a character creation draft holds its quirks under. |
| `DEFAULT_REVERIE_HELD_LIMIT` | 7 | The default of `QuirkConfig.reverie_held_limit`. |
| `DEFAULT_REVERIES_PER_WEEK` | 1 | The default of each source's weekly count on `QuirkConfig`. |

### What each kind is called: one row (ADR-5381-I)

The negative quirk is a Struggle. The owner renamed it from "Hang-up" on 2026-12-05.

```python
from world.secrets.constants import LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES, GOAL_ENTRY_NAMES
# STRUGGLE_ENTRY_NAMES = EntryNames("Struggle", "Struggles")
QuirkKind.STRUGGLE.names.plural          # "Struggles"
QuirkKind.STRUGGLE.names.lower           # "struggle"
QuirkKind.STRUGGLE.names.with_article    # "a struggle"
QuirkKind.STRUGGLE.names.typed_word      # "struggle", the word a telnet player types
one_of_entries(LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES)   # "a like or a struggle"
all_of_entries(LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES)   # "likes and struggles"
```

The three rows of `EntryNames` in `world/secrets/constants.py` are the only place the server
spells the name of a like, a struggle or a goal. `QuirkKind` and `EntryKind` take their labels
from them (`ENTRY_KIND_NAMES` maps a stored value to its row, and `.names` on either enum
reads it). Every other server text that names a kind is put together from the rows: the
refusals in `types.py`, the lever readings (`mechanics.levers._build_readings`), the seeded
lever descriptions (`seeds.levers.category_descriptions`), the XP and development record
lines, the model help text, the Required content text, the seeded Final Touches headings,
and on telnet the command's words, its lines and the help of `quirk`, `goal` and `sheet`.
The rows are in the secrets package because the lever readings, `DevelopmentSource` and
`SecretProvenance` name a kind and must not import the quirks package. The web client's rows
are `ENTRY_LABELS` in `frontend/src/quirks/labels.ts`.

A kind's stored value (`struggle`) is code and does not follow its name. To give a kind
another name for players, change its row in `world/secrets/constants.py` and its row in
`frontend/src/quirks/labels.ts`, and on a database where staff have already written the copy
row `finaltouches_struggles_heading`, that row. Do not type a kind's name in a string:
`integration_tests/fuzz/test_entry_name_properties.py` renames a kind in its row and fails
for a text that kept the old name.

A character's quirks are listed in the order of the stored value (`Quirk.Meta.ordering`,
`CharacterSheet.quirk_rows`), so likes come before struggles, oldest first within each kind.

The conditions system used the same word for a character fighting off a condition that has
a hold on them. Since 2026-12-06 people read "Break Free" for that (the Break Free meter,
the "Break free outcomes" rows; `docs/systems/conditions.md`), and only the conditions code
names still say `struggle` (`ConditionStruggleBand`, `struggle_situation`).

---

## Models

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `Quirk` | One like or struggle a character holds | `character` (CharacterSheet), `kind`, `name`, `description`, `status`, `created_at`, `updated_at`, and the four visibility columns below |
| `TaggedCheck` | One roll, or one interaction with no roll, its player said is about an entry: the record of a goal or a quirk | `character`, `goal` and `quirk` (nullable, RESTRICT), `outcome` (the final result tier), `check_type` (the check the roll made, nullable, SET_NULL), `consequence_outcome` (the stored roll, when the path stores one), `interaction` with `interaction_timestamp`, `recorded_act`, `goal_bonus`, `reverie_spent`, `note`, `game_week`, `development_settled` (set by the weekly run), `created_at` |
| `StoredCheckContext` | What a player chose for a roll that has not happened yet | `scene_action_request` or `combat_round_action` (exactly one, one-to-one), `goal`, `quirk`, `spend_reverie` |
| `QuirkJournalLink` | Says that one journal entry is about one like or struggle | `journal` (one-to-one to `GoalJournal`, the row's key, CASCADE), `quirk` (RESTRICT) |

A quirk has no point value. Quirks are read off the sheet through
`CharacterSheet.quirk_rows`, a cached list a quirk's own save or delete clears (ADR-0278),
as `goal_rows` is for goals.

### Who can see an entry: `VisibleEntry`

A like, a struggle and a goal are each an *entry*. `Quirk` and `CharacterGoal` both take four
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
| `sync_rumor_secret(entry)` | Rewrites the rumor's text after the entry was edited, by a player or by staff in the admin (`QuirkAdmin` and `CharacterGoalAdmin` call it from `save_model`). |
| `retire_entry_secret(entry)` | Lets go of the secret before the entry itself is deleted. |
| `release_rumor_secret(secret)` | Deletes a let-go secret unless something else stands on it. |
| `entries_shown_to_others(entries, viewer_sheet=)` | The one read rule for a viewer who is neither the entry's player nor staff. |
| `rumor_levels(entries)` / `visibility_keys_of(entry, levels)` | A rumor's level for a list, in one query, and the four keys as the API sends them. |
| `compose_rumor_content(subject, name, description)` | The rumor's text: `"<character's name>: <entry name>. <description>"`. |

### A rumor is a Secret (ADR-5381-D)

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

The viewer's character is the one the viewer is on (the request's acting persona), since
knowledge is the character's and not the account's. An inactive or hidden entry keeps its
visibility columns and is shown to nobody else while it is not active.

---

## Reveries

A reverie is a small currency a character spends to lift the result of a roll one tier
(rulings 33 to 41). A character holds up to 7 and a new character holds none. A character
earns at most 3 in a game week: one from a like, one from a struggle and one from written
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
| `like_reveries_per_week`, `struggle_reveries_per_week`, `goal_reveries_per_week` | 1 each | `reveries_per_week` |
| `goal_completion_xp` | 10 | `world.goals.services.complete_goal` |
| `crashout_fatigue` | 10 | `crashout_fatigue_for`: the flat fatigue a crashout adds, before the crashout lever. |
| `crashout_dismay` | 2 | `run_crashout`: the points of Dismay a crashout adds, before the bearer's build rate. |
| `dismay_condition` | empty | (PROTECT: a condition template that is Dismay cannot be deleted) `run_crashout`: the `ConditionTemplate` that is Dismay, set by staff. While it is empty a crashout adds no Dismay, and the Required content page lists it (`dismay-condition`). What Dismay does to recovery is content on the condition, read by the fatigue system and never by this app: a modifier effect on each level, on the target `fatigue_regain` / `mental` (25, 50 and 100 percent less mental fatigue regained; Required content row `dismay-slows-mental-regain`; see `fatigue.md`). |
| `tagged_check_first_xp` | 3 | `tagged_nomination_awards`: the first step of a character's second nomination award of the week, the one for nominations of tagged rolls. It is 3 as the regular award's first step is (see "Rewards from a tagged check"). |
| `tagged_development_cap_per_level` | 100 | `tagged_development_weekly_cap`: the most development the cards pay a character in a game week, for each level of the character. |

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

A reverie that is paid is told to its player in one private line, `REVERIE_EARNED_LINE`
("You gain a reverie. 3 of 7."; placeholder wording), through `tell_player` once the
enclosing transaction commits, so neither caller sends it. Bare `quirk` on telnet ends its
list with the reveries held (`REVERIES_HELD_LINE`, "Reveries held: 3 of 7.").

The caller decides that something was earned. Two callers exist:
`world.goals.services.log_goal_progress` asks for the goal source's reverie when an entry
names a goal, and `settle_check_context` asks for a like's or a struggle's when a roll about
one ends in Success or better.

### Levers

Four targets in the `reverie` category, two in `tagged_check_tier`, one in `crashout`,
two in `tagged_development` and two in `tagged_resonance`
(`world/mechanics/constants.py`, registered in `LEVER_TARGETS`), each read through
`lever_total` or `lever_totals` and 0 until staff author its target:

| Category / target | Reader | Effect |
|---|---|---|
| `reverie` / `held_limit` | `reverie_limit` | Adds to the 7 a character may hold |
| `reverie` / `likes_per_week` | `reveries_per_week` | Adds to the 1 a week from likes |
| `reverie` / `struggles_per_week` | `reveries_per_week` | Adds to the 1 a week from struggles |
| `reverie` / `goals_per_week` | `reveries_per_week` | Adds to the 1 a week from goals |
| `tagged_check_tier` / `like` | `open_check_context` | Difficulty bands added to a check about a like (a negative total makes it easier) |
| `tagged_check_tier` / `struggle` | `open_check_context` | The same for a check about a struggle |
| `crashout` / `fatigue_percent` | `crashout_fatigue_for` | Percent more or less of the fatigue a crashout adds (Easygoing -50, Insufferably Smug +200; percentages add) |
| `tagged_development` / `struggle` | `process_weekly_tagged_development` | Development a successful roll about a struggle pays in the weekly run (Real Winners Quit is 20) |
| `tagged_development` / `like` | `process_weekly_tagged_development` | The same for a roll about a like (the twin of Real Winners Quit, not named yet) |
| `tagged_resonance` / `quirk` | `tagged_resonance_bonus` | Resonance added when the act of a roll about a like or a struggle is marked (Voracious is +1 a rank) |
| `tagged_resonance` / `goal` | `tagged_resonance_bonus` | The same for a roll about a goal (Rapacious is +1 a rank) |

There is no lever for a weekly total. The words a player reads for each lever are in
`world/mechanics/levers.py` and are placeholders the owner has not ruled on.

### Every lever #5381 added

A lever is a number staff attach to a card in the admin, and the code asks for it by name
(`lever_total(sheet, category, target)`). Each reads 0 until staff author its
`ModifierTarget` row and put it on a card, so nothing changes on production until #5341 is
worked through. This table lists every lever that #5381 added or first wired for the
personality cards. For each lever it names the card the approved spec gives it to and the
number the spec states. The cards and their numbers are the owner's content, and none is
created by code. The
reader of each lever is described in the document named in the last column.

| Category | Target | Unit | Card in the spec | Detail |
|---|---|---|---|---|
| `goal_points` | `total_points` | flat goal points | Alarmingly Ambitious +30, Hubris +10 | `goals.md` |
| `goal_points` | `per_goal_limit` | flat goal points | Hubris +10, Meek -25 (the limit becomes 5) | `goals.md` |
| `goal_points` | `flat_bonus` | percent of a rank on the goal named on a check | Meek +5 | `goals.md` |
| `goal_points` | `applications_per_day` | draws of a goal's bonus a day | no card yet | `goals.md` |
| `reverie` | `held_limit` | reveries held | Patient +3 (holds 10) | this file, "Reveries" |
| `reverie` | `likes_per_week` | reveries a week | Hedonistic +1 | this file, "Reveries" |
| `reverie` | `struggles_per_week` | reveries a week | Abstemious +1 | this file, "Reveries" |
| `reverie` | `goals_per_week` | reveries a week | no card yet | this file, "Reveries" |
| `tagged_check_tier` | `like` | difficulty bands | Abstemious +1 | this file, "The check context" |
| `tagged_check_tier` | `struggle` | difficulty bands | Hedonistic +1 | this file, "The check context" |
| `crashout` | `fatigue_percent` | percent | Easygoing -50, Insufferably Smug +200 | this file, "The crashout" |
| `tagged_development` | `struggle` | development points | Real Winners Quit 20 | this file, "Rewards from a tagged check" |
| `tagged_development` | `like` | development points | the twin of Real Winners Quit (not named yet) 20 | this file, "Rewards from a tagged check" |
| `tagged_resonance` | `quirk` | resonance | Voracious +1 a rank | this file, "Rewards from a tagged check" |
| `tagged_resonance` | `goal` | resonance | Rapacious +1 a rank | this file, "Rewards from a tagged check" |
| `fatigue_cost` | `physical`, `social`, `mental` | percent | Shy +50 on `social` | `fatigue.md` |
| `fatigue_regain` | `physical`, `social`, `mental` | percent | no card; Dismay's levels cut `mental` by 25, 50 and 100 as a condition | `fatigue.md` |
| `fatigue_capacity` | `physical`, `social`, `mental` | flat points | no card yet (ruling 62: a card may raise capacity) | `fatigue.md` |
| `condition_intensity_percent` | one target for each condition, linked by `target_condition` | percent on how fast the condition builds | Melodramatic +100 on Dismay; Anger Issues +100 on Angry; Vainglorious +100 on Embarrassed; Shameless -100 on Embarrassed, Humiliated and Shamed; High Functioning Addict, a slower build on Intoxicated, Dusted and Hazed, once staff author those rows | `conditions.md` |
| `condition_penalty_percent` | one target for each condition, linked by `target_condition` | percent on the condition's check penalties | High Functioning Addict, smaller penalties on Intoxicated, Dusted and Hazed, once staff author those rows | `conditions.md` |
| `condition_control_percent` | one target for each condition, linked by `target_condition` | percent | no card; no rule reads it yet | `conditions.md` |
| `gear_percent` | `allure`, `majesty` | percent on what worn gear gives | Cleans Up Well +50 on each | `mechanics.md` |
| `gear_percent` | `fine_materials` | percent on the prestige worth of worn materials and gems (#6158) | no card yet | `mechanics.md` |
| `social_defense` | `tier` | difficulty tiers on a social check against the holder | Painfully Naive -1, Cynical +1 | `checks.md` |
| `social_defense` | `subtle_tier` | difficulty tiers, subtle actions only | Oblivious +1 | `checks.md` |
| `social_defense` | `trusted_tier` | difficulty tiers, when the holder has a relationship thread toward the actor | Trusting -2 | `checks.md` |
| `thread_cost` | `relationship_imbue_percent` | percent on growing a relationship thread | Paranoid +25, Trusting -10 | `magic.md` |
| `thread_cost` | `relationship_pull_flat` | resonance on pulling a relationship thread | Cynical +1 | `magic.md` |
| `reputation_loss` | `general` | percent on a loss of reputation | Shameless +100 | `societies.md` |
| `fame_gain` | `general` | percent on fame gained | Center of Attention +50 | `societies.md` |
| `check_rank` | `social` | ranks on a social check | Insufferably Smug +1 | `checks.md` |

The first three condition categories existed before #5381 with no reader. #5381 wired the
build rate and the penalty and gave all three a real link to their condition
(ADR-5381-B, ADR-5381-C).

Five things a card does in the spec are settings on the card and not levers. They are
described in `distinctions.md`:

| Setting | Card in the spec |
|---|---|
| `SocialFatiguePresenceRule` (a percent on social fatigue by who is present) | Extrovert, Introvert |
| `DistinctionCrashoutCondition` (a condition a crashout builds) | Anger Issues (anger), Vainglorious (Embarrassed), Hubris (10 Dismay on a failed roll about a goal) |
| `Distinction.granted_condition` (a condition the card gives) | Somehow Always Spotless (Spotless) |
| `DistinctionPurseDrain.is_random` and `takes_whole_purse` | Somehow Always Broke |
| `Distinction.mutually_exclusive_with` (cards that exclude each other) | Meek with Alarmingly Ambitious and Hubris; Hedonistic with Abstemious; Extrovert with Introvert; Trusting with Paranoid; Painfully Naive with Cynical; Shameless with Vainglorious; Oblivious with Cynical |

The rest of the spec's cards use targets that existed before #5381:

- Insufferably Smug, Center of Attention and Vainglorious give allure, and Center of
  Attention also gives majesty.
- Paranoid and Oblivious change Perception checks, Melodramatic changes Performance checks
  and Center of Attention changes Stealth checks. Each is a bonus on one check type.
- Secretive gives an aspect.
- Meticulous, Tireless and Indolent use the action point targets.
- Dangerously Overconfident changes the read of an opponent.

The two addiction cards are High Functioning Addict and the card that starts a character
with an addiction. A player can take both (owner ruling 2026-12-05: no "Not Yet
Implemented" mark). High Functioning Addict has two halves. Its condition half works as
soon as staff author its rows: the penalties of being drunk or high are smaller
(`condition_penalty_percent` on Intoxicated, Dusted and Hazed) and the extreme levels are
harder to reach (`condition_intensity_percent` on the same three), through the readers
#5381 wired for every condition. Its withdrawal half (withdrawal lasts twice as long) waits
for #5427, which builds addiction and withdrawal. The card that starts a character with an
addiction does nothing until #5427.

---

## The check context (check_context.py)

A quirk or a goal never calls for a check of its own. The player is already making a
check, and says it is about one goal, one like or struggle, or both (ruling 22), and may
spend a reverie on it (ruling 35). `CheckContext` (types.py) is those three things: `goal`,
`quirk`, `spend_reverie`. Effort and a thread pull are not in it; each roll path keeps its
own parameters for them.

Every roll path calls the same pair. A roll with no context calls neither.

```python
from world.quirks.check_context import (
    check_context_from_ids,     # the three request fields -> CheckContext | None
    open_check_context,         # before the roll
    settle_check_context,       # after it
    run_crashout,               # what settle runs on a tagged failure (see "The crashout")
    store_check_context,        # an action declared now and rolled later
    open_stored_check_context,  # ... opened as its roll happens
    release_check_context,      # ... or handed back when the roll never happened
    read_stored_check_context,  # a combat row's context, left where it is
    move_stored_check_context,  # ... carried to the row a held technique rolls from
    release_unrolled_combat_contexts,  # ... dropped when its action never rolled
    tag_interaction,            # a tag on an interaction with no roll
    link_recorded_act_on,       # point a tagged check at the act the same roll recorded
    set_tagged_check_note,      # the player's note on one use
)
```

| Function | What it does |
|---|---|
| `check_context_from_ids(sheet, *, goal_id, quirk_id, spend_reverie)` | Reads the three request fields every path names the same way (`tag_goal_id`, `tag_quirk_id`, `spend_reverie`). None when the request names nothing. Raises `QuirkError` for an entry that is not the roller's own or is not active. |
| `open_check_context(sheet, context, *, check_type) -> OpenedCheckContext` | Checks the entries again, uses the goal's bonus (counted against the day's budget here), reads the tag's difficulty lever and takes the reverie. The caller adds `opened.extra_modifiers` to the roll's modifiers and `opened.difficulty_shift` to its difficulty, and passes `opened.outcome_lift` to `perform_check`. Kindles the moment of a goal, and of another try, before the roll (#5618). |
| `settle_check_context(opened, check_result, *, interaction=None, consequence_outcome=None, recorded_act=None, ephemeral=False) -> TaggedCheck \| None` | Writes the `TaggedCheck`, pays a reverie earning, calls `run_crashout`, and settles the moments of the tags: a failure takes back what the goal lit, a success raises a goal and kindles a like (#5618, see `magic.md` "Clear moments"). |
| `run_crashout(sheet, tagged_check, check_result)` | The crashout: fatigue, Dismay, the conditions the roller's cards name, and one line to the player alone (see "The crashout"). `tagged_check` is unsaved (`pk` None) in an ephemeral scene. |

**The goal's bonus** is `get_goal_bonus(goal)` percent of a rank at the character's own level, used when the day's budget allows: one
use a day for the character across all goals (`get_daily_application_budget`, the
`goal_points/applications_per_day` lever). Past the budget the tag still counts and the
bonus is 0 (call 92).

**The budget is counted from use, never from a record of the roll** (the owner's ruling of
2026-12-06, ADR-5381-J). A bonus is used when a check is rolled with it, wherever the roll
is made: a stored scene, an ephemeral scene, a very private interaction, or no interaction
at all. `open_check_context` asks `world.goals.services.use_goal_bonus(sheet)`, which
counts one use on the character's `GoalBonusUsage` row (the server date and a count,
nothing else) under the character sheet's row lock, and answers False when the day's
budget is already used. The lock is held until the roll's transaction ends, so two rolls
at once cannot both get the day's last bonus. A goal whose bonus comes to 0 uses nothing.
`release_check_context` gives the use back (`return_goal_bonus_use`) for a roll that was
stopped before it was made. `TaggedCheck.goal_bonus` is the record of what a stored roll
received, and the budget is not read from it.

An action that waits for its target uses nothing when it is declared. Its bonus is asked
for when it rolls. When two actions wait at once and the first to roll uses the day's last
bonus, the second still rolls: without the bonus, still about its goal, and its record
shows a bonus of 0. An action whose target refuses or never answers rolls no check and
uses none.

**The difficulty step** is one band (`DIFFICULTY_BAND_STEP`, 15 points) for each tier of
the lever `tagged_check_tier` / `like` or `struggle`, read for the kind of the quirk named.
A goal has no such lever. With no card it is 0.

**The reverie** is taken by `open_check_context`, which is when the roll happens, never
when an action is declared. If the character holds none the roll goes ahead without the
lift and the record says no reverie was spent.

**Success and failure** are judged on the final result, after any lift (ruling 28). At
Success or better (`SUCCESS_TIER_MIN_LEVEL`) a like or a struggle asks `earn_reverie` for
its source's reverie; a goal earns from written progress, never from a roll. At Failure or
worse (`FAILURE_TIER_MAX_LEVEL`) a tagged roll runs the crashout (below). A Partial
Success neither earns nor costs.

**Nothing is stored in an ephemeral scene** (call 89): the role-play is not kept, so no
`TaggedCheck` is written there. The roll still counts: the reverie is spent, the goal's
bonus is counted against the day's budget, a success earns and a failure crashes out.

### The crashout

A crashout is what a failed roll about a goal, a like or a struggle costs (rulings 25 and
26). `settle_check_context` calls `run_crashout(sheet, tagged_check, check_result)` once,
for a tagged roll whose final result is Failure or worse. A Partial Success, a success and
a roll with no tag never reach it, and one stored action reaches it at most once, because
its stored context is deleted when its first roll opens it. It runs in an ephemeral scene
too, on a record that is never saved. In order:

1. **Fatigue.** `crashout_fatigue_for(sheet)` is `QuirkConfig.crashout_fatigue` (a flat
   10, never a share of capacity) scaled by the lever `crashout` / `fatigue_percent`
   through `scale_by_percent`. Percentages add: -50 makes it 5, +200 makes it 30, both
   together 25. A part of a point is dropped, and a total of -100 or lower makes it 0.
   `crashout_pool(check_type)` names the pool: social when the check type's category has
   `CheckCategory.is_social`, mental for any other check, never physical. The points go
   in through `add_fatigue_points`, with no cost scaling and no collapse check.
2. **Conditions.** `QuirkConfig.crashout_dismay` points (2) of the condition
   `QuirkConfig.dismay_condition` links, and nothing for Dismay while no condition is
   linked. Then each `DistinctionCrashoutCondition` row (`world/distinctions/`) of a card
   the character holds: its condition and its amount, and a row with `needs_goal_tag`
   only when the failed roll was about a goal. A cover story's card is not read. Amounts
   for one condition are added together and built once, so Hubris's row, which names
   Dismay itself, makes 12 of the 2. Each condition is added as a dose of drink is
   (`imbibe`): `apply_condition` at the amount when the character has no instance (then
   `set_stage_from_severity`, see below), `advance_condition_severity` by the amount when
   she has one. Either way the bearer's
   build rate for that condition applies once (Melodramatic at +100 doubles Dismay), and
   an application that lands nothing (a rate of -100 or lower, a resist, a prevention) is
   left alone. The crashout lever does not scale a condition.
3. **The line.** `crashout_line(pool, zone)` is the owner's wording and the only thing the
   player is told: "You become more socially fatigued. <New state>.", with "mentally" for
   the mental pool and the fatigue zone's own name (`FatigueZone`: Fresh, Strained, Tired,
   Overexerted, Exhausted) as the new state. It is sent whether or not the zone changed.
   A crashout that added no fatigue (a card at -100% on `crashout/fatigue_percent`) still
   builds Dismay and the card's conditions, and no condition tells its bearer when it is
   applied, so the player is sent the second sentence alone (`CRASHOUT_STATE_LINE`,
   "Fresh."). It goes through `tell_player`
   (`world/magic/services/gain_fatigue.py`): a SYSTEM narrative message with one
   delivery, to the roller's character sheet, pushed to that character's own sessions
   once the roll's transaction commits and kept for a player who is not connected. No
   note is stored beside it.

**Nobody else is told.** A crashout writes nothing to the room, to the interaction or to
any frame another player receives, and the line names no goal, no quirk and no reason
(ruling 26). The fatigue and the conditions show through their own surfaces.

**A first crashout reads its level from its points.** A character with no Dismay has it
applied by `apply_condition`, which starts a new instance of a template with "Has
progression" ticked at its first stage whatever the points. `_build_condition` then calls
`set_stage_from_severity(instance)` (`world/conditions/services.py`), which places the
stage by the stages' thresholds, the rule later gains and the daily fade already follow.
So the first crashout of a character with no Dismay, 2 points against Alas's threshold of
10, is at no level, and a first failed goal check with Hubris, 12 points, is at Alas. With
a silent first level authored at 1 point, the 2 points are at that level. Only the
crashout calls it: `apply_condition` is unchanged for every other caller.

### Rewards from a tagged check (rewards.py)

Three things a tagged roll pays after it has settled (rulings 50 to 53, call 93). Each is
read by the system that pays it, and nothing here is shown to anyone but the roll's own
player.

| Function | Read by | What it pays |
|---|---|---|
| `tagged_nomination_awards(nominations) -> list[TaggedNominationAward]` | The weekly nomination settlement (`progression.services.nomination_processing._pay_tagged_nominations`) | The writer's second nomination award of the week, for the people who nominated a tagged roll |
| `process_weekly_tagged_development(game_week) -> int`, `weekly_tagged_development_task()` | The weekly rollover (`game_clock.tasks._run_tagged_development`, straight after the nomination settlement) | Development a card gives for a successful roll about a like or a struggle |
| `tagged_resonance_bonus(act) -> int` | Marking an act (`magic.services.marking.record_pending_mark`) | Resonance a card adds when the roll's act is marked |

**XP for a nominated tagged roll.** A character has two nomination awards a week, each on
its own curve. The owner's rule (ruling 50 as he corrected it on 2026-12-06): "What I meant
was that a regular nomination (ie an old school vote) that for any interaction, vs one for
a goal or a quirk, are separate xp awards, with different diminishing returns. Like if
someone has had 50 interactions nominated, that is on the far downward curve of xp. If then
someone has another interaction with a struggle tagged, that's their 51st interaction nom,
but first quirk/goal nom, so tiny + full".

The regular award is unchanged and counts every nomination, of a tagged interaction or a
plain one. The second award is counted the same way from fewer nominations: `people` is the
number of distinct players who nominated the character this week, among the nominations of
the character's interactions that have a `TaggedCheck` with a rolled result (`outcome`
set). It pays `stepped_xp(people, QuirkConfig.tagged_check_first_xp)` once for the week.
The first step is 3, which is what a first regular nomination pays. In the owner's example
fifty people and fifty-one both pay 10 on the regular award, and the fifty-first, as the
first to nominate a tagged interaction, pays 3 on the second.

The second award is one curve for the character's week. It is not counted for each kind,
each entry or each interaction: a player who nominated three tagged interactions is one
person, and an interaction about a goal and a struggle counts once. A tag on a pose with no
roll earns nothing (call 95), a record that only says a reverie was spent earns nothing,
and no weekly limit is added. The award is one `XPTransaction` with the reason
`ProgressionReason.TAGGED_NOMINATION`. Its line names the kinds of entry the counted rolls
were about, in the order like, struggle, goal: "Nominated for good RP about a struggle", or
"about a like or a goal". The line never names an entry, because staff read the XP record
and may not read a tag on a very private interaction. The award is paid inside the
transaction that marks the nominations processed, so a second run pays nothing. The
nominator is paid nothing and nothing a nominator reads changes.

**Development from a tagged roll** (Real Winners Quit for a struggle, its twin for a like).
The lever `tagged_development` / `struggle` or `like` is the points one roll pays. In the
weekly run, never at the roll (ruling 53), each of the ended week's rolls about a like or a
struggle whose final result is Success or better pays the lever once for the roll and once
more for each player who nominated its interaction: the card's "20 times (its nominations
plus 1)". A Partial Success pays nothing, and a roll nobody nominated pays the lever once.
One interaction pays a kind once.

- **What is paid.** `developed_by_check(sheet, check_type)` reads what the roll checked
  from the check type the record keeps (`TaggedCheck.check_type`): each skill among its
  trait rows, heaviest first and never a stat, then each specialization among its rows
  that the character holds. The interaction's points are shared among them as evenly as
  whole points allow, the earlier ones taking the odd points. A skill is paid through
  `award_development_points` and a specialization through
  `skills.services.develop_specialization`, both with the source
  `DevelopmentSource.TAGGED_CHECK`. A check type that weighs no skill pays nothing. A
  skill a roll added at call time (a cast's Path skill) is on no row and is not paid.
- **The weekly cap.** `tagged_development_weekly_cap(sheet)` is
  `QuirkConfig.tagged_development_cap_per_level` (100) times the character's level
  (`get_character_path_level`: the primary class level, 1 with none), for likes and
  struggles together. Rolls are paid oldest first and the roll that reaches the cap is paid
  what is left.
- **A second run pays nothing.** Every `TaggedCheck` of the week that the run reads is
  marked `development_settled` in the same transaction, whether or not it paid, so a card
  gained after the run pays nothing for a settled week either.

**Resonance from a tagged roll** (Voracious for a quirk, Rapacious for a goal). A roll
gives resonance when its player marks the act it recorded. When the roll's record points at
that act (`TaggedCheck.recorded_act`), `tagged_resonance_bonus(act)` is the character's
`tagged_resonance` / `quirk` lever when the roll was about a like or a struggle, plus the
`goal` lever when it was about a goal. `record_pending_mark` adds it once, after the
weekly table and only to a mark that pays. An act is marked once, so it is once for the
interaction. The act and the link are written in the roll's own transaction on every path,
so a mark never runs ahead of the link. A roll in an ephemeral scene keeps no record, so
marking its act later adds nothing.

### An action declared now and rolled later (ADR-5381-F)

A scene action waits for its target's player to answer, and a combat action waits for the
round to resolve (`combat_round_action=...`; see "A combat action" below).
`store_check_context(context,
scene_action_request=...)` keeps the context in a `StoredCheckContext` row, which lives in
this package and points at the stored action, so neither scenes nor combat depends on
quirks. `open_stored_check_context` reads it as the roll happens and deletes it, so one
stored action is one tagged check on its first roll, however many targets it has. An entry
made inactive between the declaration and the roll is dropped without a refusal: the
target has already answered. `release_check_context` hands the context and the reverie
back, gives back the use of the day's goal bonus and takes back what opening kindled, when the
roll was stopped before it was made.

### The five roll paths

| Path | Request fields arrive as | The pair is called in | The record hangs on |
|---|---|---|---|
| A plain scene roll (`scene_self_check`, `answer_check_call`) | dispatch kwargs | `_perform_and_broadcast_self_check` (`actions/definitions/scene_checks.py`) | the roll's own line |
| A scene action | `POST /api/action-requests/` body | `_resolve_action_against_persona` (`world/scenes/action_services.py`), from the request's `StoredCheckContext` | the action's result line |
| A cast in a scene | `POST /api/action-requests/cast/` body | `_resolve_and_pose_cast` (`world/scenes/cast_services.py`) | the cast's attributed outcome pose |
| A mission step | `POST /api/missions/{id}/resolve/` body | `_resolve_check_option` (`world/missions/services/resolution.py`) | no interaction; the row holds the result |
| A combat action | dispatch kwargs of a focused declaration (backend `combat`) | `resolve_pc_technique` (`world/combat/services/techniques/pc_action.py`), from the round row's `StoredCheckContext` | the action's log row |

A cast and a mission step store no `ConsequenceOutcome`, which is why `TaggedCheck` keeps
`outcome` and `check_type` itself (ADR-5381-A). A PC resisting an NPC's scene action rolls the check herself, so the
initiator's context is not opened there. A hostile cast that seeds or feeds a fight rolls
nothing in the scene and its context is not carried into the fight. A mission's group pick
and the telnet mission command pass no context.

### A combat action

A combat action is declared in one call and rolled when the round resolves, and the
round's row (`CombatRoundAction`) is rewritten by every declaration. Combat calls into
this package through function-local imports only.

- **Declared.** `CombatRoundContext` (`world/combat/round_context.py`) reads the three
  fields on the focused slot before the pull is committed. A refused entry raises
  `ActionDispatchError(CHECK_CONTEXT_REFUSED)` carrying the `QuirkError` line, and nothing
  is recorded or charged. Once the declaration is accepted the context is stored with the
  row. Nothing is drawn or taken.
- **Rolled.** `resolve_pc_technique` opens the stored context just before the cast
  pipeline and passes the `OpenedCheckContext` through `_run_combat_technique_pipeline`
  and `resolve_combat_technique` to `CombatTechniqueResolver`. Its offense roll
  (`roll_check_with_breakdown`) adds the goal's bonus to the roll's modifiers, the tag's
  step to the difficulty, and passes `outcome_lift` to `perform_check` when a reverie was
  taken. The roll is settled after the action's log row is written, so the `TaggedCheck`
  points at that row and at the `ConsequenceOutcome` recorded against it. In a scene that
  is not stored, no record is written.
- **One declared action is one tagged check, on its first roll.** The stored row is
  deleted as it opens. An area cast rolls its offense check once for all its targets. A
  technique held over rounds is declared on one row and rolled from a copy of it;
  `move_stored_check_context` carries the context to the copy.
- **A redeclare replaces the context.** `upsert_round_action`, the one write every
  declaration makes, drops what the replaced action carried, so a new cast or a maneuver
  declared after a tagged cast starts with none. A passive arrives as its own call that
  rewrites the same row; it reads the focused action's context first
  (`read_stored_check_context`) and stores it again.
- **A compelled action carries none.** A compulsion that wins deletes the player's row,
  and the context with it, before it declares its own attack. `resolve_pc_technique`
  opens nothing for a row marked `declared_by_compulsion`.
- **An action that never rolls only loses its tag.** A cast stopped before its roll (the
  Soulfray gate, a pre-cast trigger) hands the reverie and the use of the day's goal bonus
  back (`release_check_context`).
  `release_unrolled_combat_contexts(encounter)` drops every context still stored when a
  round has resolved (`resolve_round`) and when the fight ends
  (`cleanup_completed_encounter`): the target left reach, the character was taken out
  first, or the fight ended while she was declaring. A technique still being held keeps
  its context. Nothing was taken for a context that never opened, so nothing is given back.

Not wired in combat: a Strike and the other maneuvers, a clash contribution, and the
telnet `cast` verb in a fight (its declaration kwargs are filtered and name no context).

### A tag with no roll

`POST /api/interactions/submit-pose/` takes `tag_goal_id` and `tag_quirk_id` (call 95).
The entries are checked before the pose posts, and `tag_interaction` writes one
`TaggedCheck` with no result, no bonus and no reverie once it has. It earns nothing and
costs nothing.

### Who reads it (readers.py)

`check_context_payload(interaction, viewer)` is the one builder for the scene feed's
`check_context` field (`InteractionListSerializer.get_check_context`). Never read
`Interaction.cached_tagged_checks` into a payload anywhere else.

| Reader | The tags | "A reverie was spent" |
|---|---|---|
| The record's own player (the viewer's active character, `viewer.sheet`; with none, any sheet the account plays) | Yes, and `tagged_check_id` to annotate | Yes |
| Staff | Yes | Yes |
| The scene's GM (`Scene.is_gm`, never a scene owner) | No | Yes |
| Any other player, the entry public or not | No | No |
| Anyone but the player, on a very private interaction | No | No |
| The room-wide live frame | No | No |

A reader who may read nothing gets `null`, and so does one whose only readable part is
empty, so the field's presence never says "this roll was tagged". The payload is
`{tagged_check_id, tags: [{entry_kind, id, name}], reverie_spent}`. The live `interaction`
frame carries no such field; the roller's own client refetches the row.

Before the target of a scene action has answered there is no tagged check yet, only the
stored context. The scene reads one thing of the pending action: the interaction it was
sent with carries `pending_actions`, a sentence saying the act, the target and the
initiator's own aim (`world/scenes/pending_actions.py`; `docs/systems/scenes.md`, "Scene
Action Requests"). That line is built from the request's template, target and aim alone and
never reads the
`StoredCheckContext`, so the goal, the like or struggle and the reverie stay unseen until
the roll, and then follow the table above. On the web the Context of a targeted action in
the action panel opens once the target is chosen, which is what lets it offer the thread
pull beside the goal, the quirk and the reverie.

---

## Service Functions (services.py)

| Function | Purpose |
|---|---|
| `create_quirk(character=, kind=, name=, description=, visibility=)` | A new quirk, active, private unless told otherwise. |
| `update_quirk(quirk, name=, description=, status=, visibility=)` | Changes a quirk in place; an argument left `None` keeps what it has. An edit rewrites a rumor. |
| `delete_quirk(quirk)` | Deletes a quirk with no record on it and lets go of its secret. |
| `entry_has_record(entry)` | Whether a quirk or a goal has activity on it: any `TaggedCheck` that names it, and any journal entry written about it (a goal's written progress, a quirk's `QuirkJournalLink` rows). The database refuses the delete too (`TaggedCheck.goal` and `.quirk` are RESTRICT, and so is `QuirkJournalLink.quirk`). |
| `log_quirk_entry(character=, quirk=, title=, content=, is_public=False)` | Writes a journal entry about one of the character's likes or struggles. See "Journal entries about a quirk". |
| `clean_quirk_name` / `clean_quirk_kind` / `clean_quirk_visibility` | The checks play and a draft's save share. |

A player adds and changes quirks with no limit on how many or how often (ruling 14). An
entry with a record is never deleted. Its player makes it inactive or hides it, and a later
player of the character can take it up again (ruling 15, call 90). `QuirkError` (types.py)
is the user-safe exception. A response carries its `user_message` and never `str(exc)`.

### Journal entries about a quirk

A player writes about a like or a struggle as they write about a goal (the owner's ruling
of 2026-12-06: "a like entry could be something that players also journal about, because
it could be detailing their ongoing struggle or about how their like develops").

There is one journal and one XP path (ADR-5381-K). `log_quirk_entry` calls
`world.goals.services.log_goal_progress` with no goal, so the entry is a `GoalJournal` row:
it counts against the same weekly XP cap as goal entries (the first three entries of a game
week pay 1 XP each, whatever each is about), it earns no reverie, and `is_public` decides
who else reads it, as for a goal entry. It then writes a `QuirkJournalLink` naming the
quirk, in the same transaction. The link lives here and points at the entry, so the goals
package never imports or points at quirks (ADR-0010).

- **An entry is about at most one thing:** a goal, or a quirk, or nothing. Each service
  writes one subject (`log_goal_progress` takes no quirk, `log_quirk_entry` takes no goal),
  the `log_goal_progress` action refuses a request that names both, and
  `QuirkJournalLink.clean()` refuses an entry that names a goal or belongs to another
  character. The link shares the entry's key, so an entry has at most one quirk. No
  database constraint can state the rule across the two tables.
- **A quirk of any status can be written about,** as a goal of any status can. Another
  character's quirk is refused as "No such like or struggle found.".
- **A quirk with an entry about it is never deleted** (`entry_has_record`, and RESTRICT at
  the database). Deleting the entry takes the link with it.
- **The XP record** reads "Journal entry: <title>" for a paid entry about a quirk. It names
  no quirk, because staff read the XP record and a quirk is private until its player says
  otherwise.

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
like or struggle found."

The goals update (`POST /api/goals/my-goals/update/`) takes the same four fields on each
row, and a goal row carries them (see `docs/systems/goals.md`).

| Method | Path | Does |
|---|---|---|
| GET | `/api/quirks/reveries/` | `{"held": 2, "limit": 7}` for the active character: what a roll's set-up shows beside its reverie checkbox. Reading creates no row. |

### Journal entries

| Method | Path | Does |
|---|---|---|
| GET | `/api/quirks/journals/` | The journal entries the active character has written about its likes and struggles, newest first, paginated (20 a page). `?quirk=<id>` gives the entries about one quirk and `?kind=like` or `?kind=struggle` the entries about one kind. |
| POST | `/api/quirks/journals/` | Writes an entry. Body: `quirk` (one of the character's own), `title`, `content`, `is_public` (optional). 201 with the row. |

A row is `id, quirk, quirk_name, quirk_kind, title, content, is_public, xp_awarded,
created_at`; the quirk is named as it reads now. The list is the writer's own
(`QuirkJournalViewSet`, `QuirkJournalFilterSet`): nobody reads another character's entries
here. A public entry is read by others through the public journal list
(`GET /api/goals/journals/public/`), which names no quirk. The POST runs the registry action
`log_goal_progress` with `quirk`, the action telnet's `goal log` runs, so the off-scene
gate applies. Another character's quirk is an unknown id (400).

The web client's calls are `fetchQuirkJournals(characterId, filters)` and
`createQuirkJournalEntry(characterId, body)` in `frontend/src/quirks/api.ts`;
`useQuirkJournalsQuery(characterId, filters)` and
`useCreateQuirkJournalMutation(characterId)` in `queries.ts`; the types `QuirkJournalEntry`,
`QuirkJournalPage`, `CreateQuirkJournalRequest` (generated shapes) and `QuirkJournalFilters`
(`{quirk?, kind?, page?}`) in `types.ts`. The goal side is `useGoalJournalsQuery` in
`frontend/src/goals/queries.ts`. The player's own sheet lists an entry's journal and writes
in it (see "The sheet" below); it shows the newest 20 entries about a like or a struggle
and has no way to page back further yet.

### The record of an entry

| Method | Path | Does |
|---|---|---|
| GET | `/api/quirks/tagged-checks/` | The active character's record, newest first, paginated (20 a page). `?goal=<id>` or `?quirk=<id>` gives the record of one entry. |
| GET | `/api/quirks/tagged-checks/{id}/` | One use. |
| PATCH | `/api/quirks/tagged-checks/{id}/` | Writes the player's note. Body: `note`. Only the player whose record it is may. |

A row is `id, goal, goal_title, quirk, quirk_name, quirk_kind, interaction, scene_id,
scene_name, check_name, outcome_name, success_level, goal_bonus, reverie_spent, note,
created_at`. `check_name` is the name of `TaggedCheck.rolled_check`: the record's own
`check_type`, which every roll path fills (a cast and a mission step store no roll), and
the stored roll's check for a record that names none. It and the two result fields are
null for a tag with no roll. An entry is named as it reads
now. Staff read any character's record (`?character=<sheet id>` narrows to one), except a
record on a very private interaction, or on one whose pose its writer has since deleted,
which is the player's alone. Nobody else reads a record. The PATCH runs the registry action
`annotate_tagged_check`, which telnet's `quirk note` and `goal note` run too (see "Actions &
Telnet").

### The sheet

`GET /api/character-sheets/{id}/` carries three keys for these:

- `goals` and `quirks`: the owner's and staff's full lists, each row with the four
  visibility fields. Empty for anyone else.
- `known_for`: what anyone else may read, one list of likes, then struggles, then goals. A
  row is `entry_kind` (`like`, `struggle` or `goal`), `id`, `name` (a goal's title),
  `description` and `public_reach` (`well_known` or `rumor`). Empty for the owner and
  staff, and empty under a mask or a hidden alt, where it would name the character behind
  the face.

**The page** (`frontend/src/quirks/components/sheet/`, mounted by
`character_sheets/components/sheet/SheetPanel.tsx`) draws what the server sent this viewer
and decides nothing about who may read an entry.

- **Another player** reads `KnownFor`: one "Known for" list on the public sheet, in the
  server's order, each entry with its words and "Well known" or "Rumor". It holds no
  control and asks none of the owner's endpoints.
- **The character's own player** has `OwnEntries` on the private sheet: Likes, Struggles
  and Goals side by side (one under another on a phone), read from
  `/api/quirks/my-quirks/` and `/api/goals/my-goals/` with the sheet's character in the
  `X-Character-ID` header. The Goals heading reads the points active goals use out of the
  total ("10 / 30"). Each active entry carries the visibility control Final Touches uses
  (`EntryVisibilityControls`), and a change is saved at once. An entry's name opens it
  (`EntryDetail`) to its record of uses (`GET /api/quirks/tagged-checks/?quirk=` or
  `?goal=`, the newest hundred): the day, the scene as a link where the interaction is
  stored, the check and its result or "no roll", the other entry the same roll named, a
  spent reverie, and the player's note, written or changed in place (`PATCH`). Under the
  record are the doors for what the server allows, then the entry's journal with a form
  that writes an entry (a title, the words and a "Public" tick).
  - A like or a struggle: Edit (name and description), Hide, Make inactive or Reactivate
    (`PATCH /api/quirks/my-quirks/{id}/` with `status`), and Delete, offered only while the
    loaded record and journal are both empty and asked twice (`DELETE`). A hidden one is
    folded last in its section to its name and "Hidden. N uses.", with Show. "Add like"
    and "Add struggle" write a new one (`POST`).
  - A goal: Edit (title, description, points up to `point_limit`), Complete (asked twice;
    `POST /api/goals/my-goals/{id}/complete/`, and the server's line is shown), and Retire.
    Every change but Complete is the one save of the active goals
    (`POST /api/goals/my-goals/update/`): a goal left out of it is deleted when nothing is
    on it and kept as inactive when something is, so the door reads "Delete" (asked twice)
    for the first and "Retire" for the second. An inactive goal has Reactivate. Goals that
    are no longer active are listed apart under "Past goals" and do not count toward the
    total. "Add goal" adds one.
  - A refusal is shown in the server's own words, in the row.
- **Staff, and the waiting sheet** (no character exists yet, so nothing can be written)
  read `ReadOnlyEntries`: the same three sections from the payload's `quirks` and `goals`,
  each entry with a status mark and who can see it as a word (Private, Shareable,
  "Rumor: <level>", Well known), and no control. Staff do not see a record or a journal
  here.
- The goals no longer print in the guidelines band (`GuidelinesBand`), which is now titled
  "Guidelines" and holds the enemy's public line and the Introductions.
- The Review step of character creation lists the draft's likes, struggles and goals
  read-only (name, who can see it, a goal's points) with one door back to Final Touches.

The kinds' names come from `ENTRY_LABELS`; every other word on these sections is a
placeholder for the owner. The styles are in `frontend/src/character_sheets/sheet.css`
(`.refsheet-personal*`, `.refsheet-uses*`, and the visibility control's rules under
`.refsheet`, since `cg.css` styles it only under `.interview`).

### Character creation

A draft holds its likes and struggles under `draft_data.quirks`, each
`{kind, name, description, visibility, is_shareable, public_reach, secret_level}`, and each
draft goal carries the same four visibility keys. The draft's save runs the checks play
runs. Finalize (`_write_entry_visibility`) writes the `Quirk` rows and sets each public
goal's visibility once the character stands in its start room, so a level 1 rumor is seeded
with gossip there. The waiting sheet shows the same rows and lists each rumor among the
character's own secrets.

The page is the Final Touches stage (`frontend/src/character-creation/components/
FinalTouchesStage.tsx`, with `finaltouches/PersonalEntries.tsx`). Under the personality
grid it has a Likes section and a Struggles section, each heading a help word. An entry is
written in place: a name, a description, Private or Public, the "Shareable" tick on a
private entry, and on a public one a choice of "Rumor: <level>" for each of the four
secret levels (Uncommon Knowledge first and chosen until the player picks another) or
"Well known". A goal's row has the same visibility controls. The page sends each entry's
four keys in the shape `VisibilityChoice.as_draft_keys` stores, and saves the lists with
the stage's one PATCH. The level names on the page are `SECRET_LEVELS` in
`frontend/src/secrets/types.ts`, kept in step with `SecretLevel` by hand: no endpoint
lists them.

---

## Actions & Telnet

Four registry actions wrap the services (`actions/definitions/quirks.py`): `create_quirk`,
`update_quirk`, `delete_quirk` and `annotate_tagged_check`. The web `QuirkViewSet` and
telnet `CmdQuirk` both run the first three.

`annotate_tagged_check` takes `tagged_check_id` and `note`. It writes the player's note on
one use in their own record, through `set_tagged_check_note`. The web `TaggedCheckViewSet`
PATCH runs it, and so do telnet `quirk note` and `goal note`. Another character's record
is refused with "No such record found.".

All four are off-scene acts (`OFFSCREEN_ACT_KEYS`), so the off-scene gate applies to them
as it does to the goal actions. A character who is dead, captured or unconscious is
refused the note on the web and on telnet, as that character is refused an edit to a like.

`quirk` (`commands/quirks.py`) lists both kinds; typed as `like` or `struggle` it acts on that
kind. The two words, their plurals and the command's aliases come from each kind's row of
names (`EntryNames.typed_word`, `typed_plural`), as does the help a player reads. A quirk is named by its kind and its number in the list (`like:1`, `struggle:2`), and a
hidden quirk keeps its number.

```
like add name=<text> [description=<text>]
like set <n> [name=<text>] [description=<text>]
like drop <n>
like inactive <n> | like hide <n> | like active <n>
like private <n> [shareable] | like rumor <n> [level=<1-4>] | like wellknown <n>
like list all
like record [<n>]
like note <record number>=<text>
```

`goal private|rumor|wellknown <goal>` does the same for one goal.

A journal entry about a like or a struggle is written with the verb that writes a goal
entry: `goal log like=<n> title=<text> content=<text> [public]`, or `struggle=<n>`. The
two keys are the kinds' own typed words. The reply is "You write about your like:
<title>.". A line that names a goal as well, or both kinds, is refused with "An entry is
about one thing: a goal, a like or a struggle.", and a number no quirk of the kind has
with "No quirk 'like:9' found.". Telnet has no verb that lists journal entries, for a goal
or for a quirk.

`like record <n>` lists each use of one quirk, newest first. `goal record <goal>` lists
each use of one goal. With no entry named, both commands list every use on the character's
record. Both print `commands.quirks.record_lines`. A line leads with the record's number.
After the number it says what the use was about, then the check and its result. A tag on
a pose reads "no roll" there, and a roll a reverie was spent on ends with "Reverie". The
player's note is printed on the line under its use. The list holds the 20 newest uses and
counts the rest.

`like note <record number>=<text>` and `goal note` write the note on one use
(`write_record_note`). Text after the `=` replaces the whole note, and no text clears it.
A player reads and annotates the record of the character they are on, a very private use
included. Nobody reads another character's record on telnet.

Telnet `sheet` shows a character's likes, struggles and goals to their own player and to
staff. Each line is printed as `quirk` and `goal` print it (`quirk_list_lines`,
`goal_list_lines`), and a hidden quirk and a kind with nothing written are left out.

`sheet/known [character]` shows what another viewer may read. It calls
`character_sheets.serializers.known_for`, the function behind the web sheet's `known_for`,
with the viewing character's sheet, so a rumor shows only to a character who has learned
it. `known_for` takes a required `identity_revealed` argument and returns nothing when it
is false. The telnet list is therefore empty exactly where the web list is: while the
character presents a mask the viewer has not seen through, or a named alternate identity.
Telnet works that answer out with `identity_revealed_to_viewer`
(`world/scenes/persona_display.py`), the rule `look` and the web sheet read. An empty list
reads "Nothing you know of." whatever the reason. With no character named it reads the
viewer's own as a stranger would.

---

## Tests

- `world/quirks/tests/` holds the rules no journey or property states: who may read a
  record, what each endpoint and the draft refuse, the settings row, the rumor's secret and
  the database's own refusals. It runs on the SQLite tier.
- `integration_tests/fuzz/test_tagged_roll_properties.py`: the same roll about the same
  things comes to the same end as a plain roll, a scene action, a cast and a mission step,
  and in an ephemeral scene; which entry a request may name; the difficulty step; and an
  action that waits takes its goal bonus and its reverie once, when it rolls.
- `integration_tests/fuzz/test_reverie_properties.py`: over any run of earnings, spends and
  new game weeks a character never holds more than the limit and no source pays more in a
  week than it allows; a lift of n moves a result up exactly n tiers and stops at the top.
- `integration_tests/fuzz/test_entry_name_properties.py`: a kind renamed in its one row of
  names reads renamed in every refusal, lever reading, lever description, record line and
  telnet text, and nothing else about the text changes.
- `integration_tests/fuzz/test_entry_visibility_properties.py`: whatever a character holds,
  another viewer's sheet carries exactly the entries the rules allow and no text of any
  other.
- `world/quirks/tests/test_journal.py`: an entry keeps its quirk from being deleted, in the
  service and in the database; its line in the XP record names no quirk; what the journal
  endpoints refuse and whose entries they serve. SQLite tier.
- `integration_tests/fuzz/test_personal_journal_properties.py`: over any run of entries
  about a goal, a like, a struggle, nothing, or a goal and a like at once, every written
  entry is about exactly what was named, the first three of the week are paid and no
  other, only an entry about a goal earns a reverie, and an entry asked to be about two
  things is not written.
- `integration_tests/test_likes_struggles_and_rumors_journeys.py`: a like and a struggle
  written and one made a rumor; a journal entry written about each from telnet and the web,
  read back under its quirk, with the public one read by another player; another character learns the rumor by gossip and then reads
  it on the sheet; the telnet verbs; a goal's visibility; the telnet `sheet` for its own
  player and `sheet/known` for another, which lists nothing while she wears a mask.
- `world/character_creation/tests/test_waiting_sheet_parity.py`: a draft with quirks and
  rumors is approved, and the waiting sheet equals the in-game sheet.
- `integration_tests/test_finishing_final_touches_journeys.py` (PostgreSQL tier): a draft
  saved with a well known like, a rumor struggle, a private struggle and a private goal is
  submitted and approved; her own sheet and her own endpoints list every entry, and another
  player's sheet is sent the well known like alone.
- The sheet's sections on the web: `frontend/src/quirks/components/sheet/OwnEntries.test.tsx`
  (the three sections, the record and its note, the journal, each change and what it sends,
  the server's refusal), `KnownFor.test.tsx` (another player's list, and the read-only
  sections), `frontend/src/quirks/api.test.ts` (the paths, headers and bodies), and the
  review spec `frontend/e2e/evidence/sheet-5381.spec.ts` (the production bundle with
  fixtures shaped like the serializers, both themes, 1366 and 390 pixels).
- `world/quirks/tests/test_crashout.py`: a second crashout at a card's build rate, a card
  she does not hold and a cover story, and the line: sent to the roller alone, once the roll
  commits, naming no entry and no reason. SQLite tier.
- `integration_tests/fuzz/test_crashout_properties.py`: the lever's percents add and scale
  the flat 10; only a result of Failure or worse costs, and only the social or the mental
  pool pays; each condition gains the sum of the rows that apply, at its own build rate,
  once; over a run of crashouts the settings row's numbers are added each time, the line
  names the pool's new zone, and Dismay climbs its levels by their points.
- `integration_tests/test_tagged_check_journeys.py` (PostgreSQL tier):
  `ATaggedRollThatCrashesOut` is a failed social roll about a struggle through dispatch,
  with two others watching. The module's other classes cover a roll about a goal and a
  like, who is shown the tag, a scene action and a combat action that wait for their roll,
  a tag on a pose with the record read and annotated on the web and on telnet, and the
  nominated tagged roll paid at the weekly run.
- `world/quirks/tests/test_record.py`: who reads a tag and a spent reverie, the record API,
  the check a use is named by, and the two helpers behind telnet `record` and `note`.
  `world/quirks/tests/test_admin.py`: the read-only admin list and the records it leaves
  out. Both run on the SQLite tier.
- `commands/account/tests/test_sheet_sections.py`, `SheetKnownSectionIdentityTests`: the
  regression tests for `sheet/known` under a mask and under a named alternate identity.

## Admin

`QuirkAdmin` lists and searches quirks. The four visibility columns are read-only there and
on `CharacterGoalAdmin`, because a rumor's secret has to be made or let go of with them.

`QuirkConfigAdmin` edits the one settings row; it can be added once and never deleted.
`ReveriePoolAdmin` lists what each character holds. `ReverieEarningAdmin` is read-only: the
rows are the record `earn_reverie` keeps.

`QuirkJournalLinkAdmin` lists which like or struggle each journal entry is about. A link
is written by play with its entry, so none is added or changed there; deleting one leaves
the entry as an entry about nothing. The entry itself is edited on `GoalJournalAdmin`.

`TaggedCheckAdmin` is a read-only list of the records. Nobody adds, edits or deletes a
record by hand, because a hand-made row would count as a use of an entry, draw on the
day's goal bonus and be read by the weekly rewards. The list holds the records staff may
read and no others. `readers.records_staff_may_read()` is the one filter, and the record
API applies it to staff too. A record on a very private interaction never shows in the
admin, and neither does a record on a pose its writer deleted. The list filters by reverie spent, development
settled, the quirk's kind and the result tier, and searches the character's name, the
goal's title and the quirk's name. The player's note shows on a record's own page, as the
API sends it to staff. It is not a list column and is not searched.
