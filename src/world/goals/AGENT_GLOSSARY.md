# Goals glossary

**Goal**:
One thing a character is after: a title and a description in the player's words, with goal points placed on it and a status. The bonus on a check is the points of the one goal the player names; goals are never added together (#5381).
_Avoid_: objective, ambition, aspiration

**Goal Points**:
The points a character places on active goals. The total is 30 and the most one goal may hold is 30, each moved by a card through its lever. An active goal holds at least 1 point, and only active goals count toward the total.
_Avoid_: goal allocation, goal weight

**Goal number** (`CharacterGoal.ordinal`):
A goal's number among its character's goals, unique for the character. A character's goals are one list, numbered in the order they were added, so play names "goal 3" and telnet takes the number alone (`goal set 3 points=5`). A goal keeps its number, a record included.
_Avoid_: goal index, ordinal (to a player)

**Goal Horizon** (removed):
Short term or long term, with goals numbered within each (#3621). Removed on the owner's ruling of 2026-12-06 (#5381): goals are one list.
_Avoid_: short term goal, long term goal, using the term for anything current

**Journal entry** (`GoalJournal`):
A player's written entry: a title and a text, private or public, paid 1 XP for each of the first three a character writes in a game week. It is about one goal, or about one like or struggle, or about nothing, never two. An entry about a like or a struggle is the same row with a link held by the quirks package (see Journal entry about a quirk in the quirks glossary, ADR-5381-K). Not the IC journal of `world/journals`.
_Avoid_: goal log (the row is no longer only about goals), a second journal for quirks

**Goal visibility** (#5381):
Who can see a goal: private, a rumor or well known, set by its player. The rule and its words are shared with likes and struggles; see Entry in the quirks glossary and Entry visibility in the secrets glossary.
_Avoid_: "goals are never public" (the #4106 ruling this replaced), goal privacy tier

**Goal bonus use** (#5381):
One roll made with a goal's bonus. A character has a budget of them for each server date (one, plus what a card adds), across all goals. A use is counted when the check is rolled, on the character's `GoalBonusUsage` row, whether or not anything of the roll is stored, and a roll past the budget is still about its goal and gets a bonus of 0 (ADR-5381-J).
_Avoid_: counting uses from tagged checks or interactions, goal application (the removed ledger)

**Goal Domain** (removed):
The category a goal used to sit in, a `ModifierTarget` row with `category='goal'`. Removed by #5381; a goal now stands alone.
_Avoid_: using the term for anything current
