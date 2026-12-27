# Repair the review comments of #5945, #5946 and #5948

Four stacked pull requests move made-up test data into shared builders (#5682). Base first: `claude/5682-accounts-and-checks` (#5945), `claude/5682-scenes` (#5946), `claude/5682-game` (#5947), `claude/5682-combat` (#5948). The base of #5945 is `claude/5698-stories-and-maps`. A reviewer left seven comments. #5947 has none.

## Work

1. `git fetch origin`. Read the brief of the last round, `tmp/builders.md` on the branch `claude/audit-brief`: its rules still hold. Its object comparison is `tmp/objdiff.cjs` on that branch.
2. Read the open comments: `gh api repos/Arx-Game/arxii/pulls/<n>/comments`. Repair each one in the pull request it stands on:
   - #5945: the README table gets rows for the new builder files. The comment in `evennia_replacements/queries.test.tsx` no longer names a function that is gone. Also give back the wheel level `name` where a test changed it (`checks/toastAfterWheel.test.ts`, `checks/wheelExpectation.test.ts`), because `wheelHold.ts` reads it.
   - #5946: `mode: 'pose'` returns in the two tests that are about a pose. `MOCK_SCENE` in `SceneTacticalMap.test.tsx` calls `makeSceneDetail` and names only what the file needs. Look for other tests in this pull request whose name says pose, whisper, emote or say and whose object is now of another mode, and give those back as well.
   - #5948: `makePendingAttack` in `test/utils/encounterFixtures.ts`, used by both files that write the object out, with a row in the README. The two places in `TacticalMap.test.tsx` are declared once.
3. A comment that is wrong on the facts is not repaired: say why in the report.
4. Merge each branch into the next one up, so that all four hold the repairs. Never rebase, never force a push.
5. For every branch: run the changed vitest files, `pnpm typecheck`, `pnpm lint` on the changed files. Push all four once, at the end.
6. Update the pull request bodies where a number or a sentence changed. No question marks. Check with `python3 tools/hooks/prose_complexity.py <file>`.

## Answers for the evidence check

Post one comment on #5945 and one on #5946. Each begins with the line `<!-- evidence-answer -->` and ends with: 🤖 Generated with [Claude Code](https://claude.com/claude-code). Everything in it is output you really got on the pushed commit, pasted as text.

- #5945: (a) why `vitest run` counts more tests than `vitest list` in the same files. Find the true reason, for example with the JSON reporter, and show both counts from one tool. (b) Add a required field to one server type in a scratch edit, paste the errors that `pnpm typecheck` prints, and undo the edit. (c) What the numbers of the comparison tool mean, which objects are unmatched and why, and a short list of every value that differs apart from filled-in defaults. For each such value, name the test and say why neither the component nor the test reads it.
- #5946: (a) the same explanation of 428 against 421, with the name lists compared from one tool. (b) the same account of the 46 kinds of change and the 30 unmatched objects.

If a value turns out to be read, give it back in the code instead of explaining it.

## Rules

`gh pr` and `gh issue` do not work here: use `gh api`. Commits end with `Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>`. Never write close, fix or resolve before a number like #5843 inside a sentence. Tests only: no production file changes. No new helper where one exists. Do not answer or resolve the review threads, do not take anything out of draft, and do not merge, approve, enqueue or subscribe to anything.

Your last message is the report, under 1,200 characters: the new head of each branch, what you did for each comment, the links of the two answers, and anything that was not true.
