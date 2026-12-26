Show the changed pages of pull request 5926 in a real browser, before and after. The pull request only rewrites texts of the web client in plain English and takes out some sentences. The texts are settled and the code is not yours to change. An automatic checker asks to see the pages themselves. Nobody is watching, so do not stop to ask. `gh issue` and `gh pr` do not work here; use `gh api` with REST paths. Read CLAUDE.md, tools/skills/real-testing/SKILL.md, and in `frontend/e2e/` the files support/gameHarness.ts, support/evidencePage.ts, evidence/5924-seen-in-a-browser.spec.ts on the branch `claude/repairs-four` (the newest pattern), evidence/codex-restricted-4191.spec.ts, evidence/covenant-refusals-5794.spec.ts and combat.spec.ts first. They show how a spec gives the real bundle a made-up server and takes pictures.

Setup: work on the branch `claude/words-web` (its tip). `cd frontend`, `pnpm install --frozen-lockfile`, `pnpm build`. The download of the pinned Chromium is refused here: use `E2E_CHROMIUM_EXECUTABLE=/opt/pw-browsers/chromium`. Run with `pnpm exec playwright test --config e2e.evidence.config.ts <spec>`. The base of the pull request is `claude/words-server`: `git diff origin/claude/words-server...origin/claude/words-web -- frontend/src` is what it changes.

Write one file, `frontend/e2e/evidence/5926-pages-in-plain-words.spec.ts` (the name starts with a number so that its pictures come first; the checker opens only the first twenty, so take twenty at most). One picture for each of these pages at 1280 pixels wide, and a second one at 390 pixels for the four marked (phone):

1. Register (phone).
2. The page after signing up that waits for the verification email (phone).
3. The page of a verification link that worked, and of one that did not.
4. The page of an account that is not verified yet (phone).
5. The page for an address that does not exist.
6. How to start (phone).
7. Settings, and the account page with its password card and recovery codes.
8. The Codex before an entry is chosen, once signed in and once signed out.
9. Tidings with no tidings, and the list of tables when there are none.
10. A realm's page.
11. The Hall's dialog that freezes a character.
12. The panel that imbues a thread, after an answer of the server with `blocked_by` set to `ANCHOR_CAP`. In the same test, assert the sentence for each of the other four codes in `src/world/magic/types/threads.py`, and that `NONE` shows no such line.
13. The fight panel with a character who holds a wind-up that has taken 12 damage (`downgrades: 12` in `sustained_actions`). It reads "(weakened by 12 damage)". With 0 it shows no brackets.
14. A pledge at a shrine.

In each test assert the new sentences exactly as the pull request has them. Give the made-up server payloads the shape that the generated types in `frontend/src/generated/api.d.ts` ask for. If a page cannot be reached with a made-up server in reasonable time, leave it out and say so.

Look at every picture yourself. The question to answer for each is: does the page look whole now that a sentence is gone. Look for an empty box, a heading with nothing under it, a gap, a button with no hint what it does, or a fact that a player needs and that no longer stands anywhere on the page. Compare with the same page built from `origin/claude/words-server` in a second worktree. If something is lost or looks broken, do not repair it: describe it exactly, with the file and the sentence.

No new product code, no new wording, no change of a config, no other file. Run `pnpm typecheck`, eslint and prettier on the file. Run your spec three times in a row, all green, before you push.

Hand over:
- Commit only that one file. The message ends with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`. Never put close, fix or resolve before an issue number inside a sentence. Before the push, `git fetch origin claude/words-web` and rebase your one commit on its tip. Push once to `claude/words-web`. No force-push. Pictures are never committed: CI takes them.
- Then post one comment on pull request 5926 with `gh api repos/Arx-Game/arxii/issues/5926/comments`. Say which commit you ran. Then a table with one row for each page: the text that is gone or was rewritten, where the page says that fact now, and whether the page looks whole. Then the test output. Plain words. Do not begin the comment with an HTML marker. End it with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. If posting is refused, put the text in your last message.
- The repo is public: no secrets, no personal details, and never describe how a missing check could be misused.
- Do not take the pull request out of draft or put it into draft, do not approve, merge or enqueue anything, do not touch another branch, issue or pull request, do not wait for CI, unsubscribe from the pull request, do not schedule a later visit. End with a short report.
