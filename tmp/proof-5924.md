Prove six repairs of pull request 5924 in a real browser. The repairs are built and tested, and their code is not yours to change. An automatic checker asks to see the page itself, because so far these six are shown only by component tests. Nobody is watching, so do not stop to ask. `gh issue` and `gh pr` do not work here; use `gh api` with REST paths. Read CLAUDE.md, tools/skills/real-testing/SKILL.md, and in `frontend/e2e/` the files support/gameHarness.ts, support/evidencePage.ts, evidence/a-scene-on-a-phone.spec.ts, evidence/voyage-leader-and-market-link.spec.ts, evidence/roll-context-5381.spec.ts, evidence/begin-round-5753.spec.ts, evidence/cg-pass-5148.spec.ts and combat.spec.ts first. They show how a spec gives the real bundle a made-up server and takes pictures.

Setup: work on the branch `claude/repairs-four` (its tip). `cd frontend`, `pnpm install --frozen-lockfile`, `pnpm build`. The download of the pinned Chromium is refused here: use `E2E_CHROMIUM_EXECUTABLE=/opt/pw-browsers/chromium`. Run with `pnpm exec playwright test --config e2e.evidence.config.ts <spec>`.

Write one file, `frontend/e2e/evidence/5924-seen-in-a-browser.spec.ts` (the name starts with a number so that its pictures come first; the checker opens only twenty). Six tests, one for each point, and for each one picture of the page at the moment that matters. Keep the helpers small and use the ones in `support/`.

1. Somebody cast at Tobias, and a fight began around him. The server says so with `may_join_after_attack` in `GET /api/combat/<id>/`. His page shows "You were attacked." and the button Join Encounter. Press it, and assert the request that goes out. The same page without that field set shows neither.
2. On a phone (390 by 664, touch), in character creation: tap a hair, an eye and a skin color. Each tap sends its save (assert the body of each PATCH), and after a reload of the page the three colors are the chosen ones, read back from the made-up server that kept them. Then cut the next save (abort the request), tap another color, and read "That did not save. Try again."
3. The leader of a voyage has Depart and Cancel on the web card. Press each in its own run, and assert what goes out.
4. An idle game page whose socket the server closes with code 1000 and an empty reason (what a restart does) opens a new socket by itself. Assert the second connection and that the page is in the world again. The test does nothing between the two.
5. On the game page, a check that a GM called for shows its card with the button Roll. Press Roll, and assert what goes out.
6. A crowded fight. Send the frames of one round with eleven result lines to an open fight page, and count the requests to `GET /api/combat/<id>/` that the browser makes. Print the number.

An expected result comes from the point above and never from what the code does. If a point turns out not to hold, do not bend the test: leave it failing out of the file, and describe exactly what you saw.

Then show the state before the repairs for points 1, 2, 4, 5 and 6: build the web client of `origin/main` in a second worktree, run your spec against that bundle, and keep the failing output. Some of the page's requests may differ there: say so where it matters.

Give each player-facing sentence exactly as the page has it. No new product code, no new wording, no change of a config, no other file. Run `pnpm typecheck`, eslint and prettier on the file. Playwright runs of your spec three times in a row, all green, before you push.

Hand over:
- Commit only that one file. The message ends with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`. Never put close, fix or resolve before an issue number inside a sentence. Before the push, `git fetch origin claude/repairs-four` and rebase your one commit on its tip. Push once to `claude/repairs-four`. No force-push. Pictures are never committed: CI takes them.
- Then post one comment on pull request 5924 with `gh api repos/Arx-Game/arxii/issues/5924/comments`: which commit you ran, and for each of the six points what you did, what you expected, what you saw, the output after, and the output on main before. Plain words. Do not begin the comment with an HTML marker. End it with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. If posting is refused, put the text in your last message.
- The repo is public: no secrets, no personal details, and never describe how a missing check could be misused.
- Do not take the pull request out of draft, do not approve, merge or enqueue anything, do not touch another branch, issue or pull request, do not wait for CI, unsubscribe from the pull request, do not schedule a later visit. End with a short report.
