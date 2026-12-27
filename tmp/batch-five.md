# Two pieces of work before the first players arrive, 27 December, evening

Read `tmp/finish.md` on the branch `claude/audit-brief` first: `git fetch origin claude/audit-brief`, then `git show origin/claude/audit-brief:tmp/finish.md`. Everything in it holds here, with these changes:

- There is no paused branch. Your part says which branch you start from.
- At most 15 files for each pull request. No migration, no new model, no new setting.
- Faults are repaired, not filed. The body gets the line `No issue: <reason>`.
- A regression test is written first, seen failing on the old code, and has `@tag("regression")` (Python) and a docstring or comment that begins `Regression for #<your pull request's number>.` Paste the failure and the pass into the body.
- A fix for a fault that is in `main` also extends the reviewer agent in `tools/agents/` whose class it belongs to, by a few lines.
- Run `tools/agents/lean-diff-reviewer.md` on your diff with a fresh subagent and act on its verdict.
- When GitHub's tests are done, read what is red and repair it, if your session is still running. Never end your turn to wait. Write the pull request for somebody who goes on from it.

Your message names ONE of the parts below.

## fight-panel

The fight panel shows some people on the wrong side, or with the wrong health. One pull request, branch `claude/fight-panel`, started from `origin/claude/duel-sides` (pull request #5987) and with that branch as its base. Title: "Bug fix: the fight panel shows everybody on their own side". Read #5987 first: it wrote `frontend/src/combat/duelSides.ts`, and it says how a duel is stored: each duelist is a participant and also an opponent row, and the opponent row holds the health of the duel.

1. In a duel the Health bar among a player's own pools, and the health in the row under Players, show the character's real health. A duel never lowers that, so a player who is losing sees a full bar there. In a duel both places show the health of the duel, which the opponent rows already carry. Outside a duel nothing changes.
2. A companion who fights for the players is an opponent row with the allegiance `ally`. Every fight lists it under the heading "Opponents", in the list of combatants and in the targets of a technique. Put it under a heading for allies in both places. Who can be a target does not change: only the heading and the place change. `CombatTacticalMap.tsx` already reads `allegiance`.
3. The tactical map may draw each duelist twice when the room has positions, once from each of the two rows. Prove it first. If it is so, draw each person once.
4. A fight that begins with a cast on another player may list the struck player as an opponent and as an ally at once. Prove it first. If it is so, find out which of the two the server means, and show only that one.
5. One helper answers "which side is this row on" for all of these places. Do not write a second one beside `duelSides.ts`.
6. A picture spec in `frontend/e2e/evidence/` shows a duel that the player is losing, and a fight with an allied companion. Extend `end-a-duel-5840.spec.ts` where that is simpler.

## first-evening

The last play-through before players are invited. Read `tmp/play.md` on the same branch for how to set up, how to play, what a finding is, how to repair, and how to report. The game to play is `origin/claude/alpha-tryout`: today's `main` with nine finished pull requests in it. As a superuser, press every group on `/admin/_default_rows/`, and make the few things beside that which a game needs (an area with four rooms, a Beginning that can be finished), as staff would.

Four people, who do not know each other, on the first evening that the game is open:

- one on a desktop browser, one on a phone (390 by 844, touch), one on telnet alone, and one who is a Game Master.
1. The three players sign up and make a character through the pages. One of them stops halfway, closes the browser and comes back. Staff approve all three, and send one back once for a change.
2. All enter the game. They look around, find out who else is there, meet in one room, and begin a scene. For at least an hour of real play they pose, say, whisper, use a mood, a language, a table, a mask, look at each other, and give each other things. A stranger walks in and out. One loses the connection and comes back. One uses two tabs.
3. The Game Master runs a short adventure for them: a check, a fight against two opponents with every kind of technique the three have, somebody who falls, somebody who heals, and the end of the fight.
4. Two of them fight a duel, once to the end and once ended by both. Wards, area attacks and guarding are used in it.
5. They finish the scene, read it again on the web, write a journal, send a letter, add each other as friends, and log off. They come back "the next day" and find what they expect.
6. In the same hour a staff member approves a character, answers a request, and looks at one report.

Every message on the screen and on telnet is read as those people would read it. Say in the report, for each of the six steps, whether a person can do it without help, and where they would stop.

Repairs: at most two small pull requests, each on a branch of its own (`claude/first-evening-<word>`) that starts from the fetched `origin/main` and has the base `main`. If the file you repair is changed by one of the nine pull requests, start from that pull request's branch and name it as the base. Report the rest. A finding about privacy or permissions goes in your report only.

## Report

Your last message, under 1,100 characters: each pull request with its head commit and size, what you decided, what you left out and why, and any fault you saw in other code. For `first-evening`, the findings come before it, one message for each.
