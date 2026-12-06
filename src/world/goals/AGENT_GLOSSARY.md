# Goals glossary

**Goal**:
One thing a character is after: a title and a description in the player's words, with goal points placed on it and a status. The bonus on a check is the points of the one goal the player names; goals are never added together (#5381).
_Avoid_: objective, ambition, aspiration

**Goal Points**:
The points a character places on active goals. The total is 30 and the most one goal may hold is 30, each moved by a card through its lever. An active goal holds at least 1 point, and only active goals count toward the total.
_Avoid_: goal allocation, goal weight

**Goal Horizon**:
Short term or long term (`GoalHorizon`). Goals are numbered within their horizon in the order added (`CharacterGoal.ordinal`), so play can name "my third short term goal" or "goal 1 under long term" (#3621).
_Avoid_: goal tier, goal length

**Goal visibility** (#5381):
Who can see a goal: private, a rumor or well known, set by its player. The rule and its words are shared with likes and struggles; see Entry in the quirks glossary and Entry visibility in the secrets glossary.
_Avoid_: "goals are never public" (the #4106 ruling this replaced), goal privacy tier

**Goal bonus use** (#5381):
One roll made with a goal's bonus. A character has a budget of them for each server date (one, plus what a card adds), across all goals. A use is counted when the check is rolled, on the character's `GoalBonusUsage` row, whether or not anything of the roll is stored, and a roll past the budget is still about its goal and gets a bonus of 0 (ADR-5381-J).
_Avoid_: counting uses from tagged checks or interactions, goal application (the removed ledger)

**Goal Domain** (removed):
The category a goal used to sit in, a `ModifierTarget` row with `category='goal'`. Removed by #5381; a goal now stands alone.
_Avoid_: using the term for anything current
