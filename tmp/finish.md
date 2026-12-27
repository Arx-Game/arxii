# Finish paused work and hand it over in small pull requests

You work on Arx II, a multiplayer role-playing game with a Django/Evennia backend and a React frontend. `Arx-Game/arxii` is cloned here. Nobody is watching, so do not stop to ask. Use your judgment, and list each decision under "Decisions made" in the pull request. Your message says what is yours. Work alone, except for the reviewers named below.

## 1. Read

- `CLAUDE.md` first, and follow it. Then `docs/testing/README.md`, `tools/skills/running-tests/SKILL.md`, and `tools/skills/real-testing/SKILL.md`.
- The issue: `gh api repos/Arx-Game/arxii/issues/<N> --jq .body`, and its comments. `gh issue` and `gh pr` do not work here. Use `gh api` with REST paths.
- What an audit found today about your issue: `git fetch origin claude/issue-audit-one`, then `git show origin/claude/issue-audit-one:tmp/issue-audit/report-one.md`, the section with your number. Check what it says against the code before you rely on it.
- "Setting up a fresh Linux machine to run both test tiers" in `gh api repos/Arx-Game/arxii/issues/5697 --jq .body` has a setup script. Copy it out, read it, and run it.

## 2. Build

- First run `git fetch origin main`. The clone's own `origin/main` is days old, although its files are current. Start each branch from the fetched `origin/main`, or from the branch it stacks on, and compare your diff with the fetched one.
- Where a paused branch exists, continue it: check it out, merge `origin/main` in, and settle the conflicts. For a test that main changed after the branch began, main's rule wins and the branch's tidier form is applied to it again. No test that somebody added on main since may get lost. No force-push.
- The limit is 50 files or 10,000 changed lines for each pull request, tests and docs included. Take these in order: less scope, a simpler build, and only then several pull requests. Each part stands alone, passes alone, and stacks on the one before (its base is that branch).
- Repair what the issue names and nothing beside it. No new model, no new setting, no migration, no new CI check, no feature nobody asked for.
- Production code changes only where your message or the issue says so. Never change it to suit a test.
- A test that goes needs the file and the line of the test that keeps its rule, or the reason why the rule needs none. Put that list in the body, or in `docs/testing/ledger/` when it is long.
- Text a player reads: short complete sentences in plain words, no dash, no semicolon, no middle dot. A fresh subagent with `tools/agents/plain-prose-reviewer.md` reads each new sentence.
- When a part is finished, send its diff to ONE fresh reviewer that is told only to find what is wrong with it. Repair what is real.

## 3. Check

- The test modules you changed, on SQLite and, when they are tagged for Postgres, on Postgres. `ruff check`, `ruff format`, `uv run pre-commit run ty --all-files`. In `frontend/`: `pnpm typecheck`, `pnpm lint`, and the changed tests. Never the whole suite and never `just regression`: GitHub runs everything.
- Compare a failure with `origin/main` before you look for a fault of yours. Some tests pass on Postgres only.
- Run suites that do not depend on each other side by side. Split a run that takes longer than ten minutes. Wait in the foreground with short checks: a session that ends its turn to wait is never woken again. Never pipe a test run or a commit through `tail` or `head`.
- A changed screen gets one picture spec in `frontend/e2e/evidence/`, like the ones there, so that CI takes the pictures. Never commit a picture. The browser here is `E2E_CHROMIUM_EXECUTABLE=/opt/pw-browsers/chromium`.

## 4. Hand over

- Commits end with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`. Push each branch once, when everything passes.
- Open each pull request as a DRAFT with `gh api repos/Arx-Game/arxii/pulls`. The title says what kind of change it is, in a few plain words. The body tells the story to somebody who was not here: first "Stacked on #..." if it is, then "At a glance", the rest in `<details>` blocks, before and now, "Decisions made", "Left out", and the evidence with pasted output and the commit it ran on. Claim only what you ran.
- A line of its own: `Closes #<N>` in the last part, and `No issue: part of #<N>.` in the others. A line of its own `No visual change: <reason>` when frontend files change and no screen does. The last line is `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- Never write close, fix, or resolve before an issue number inside a sentence. Check every text with `python3 tools/hooks/prose_complexity.py <file>`. No question marks.
- The repository is public: no secrets, no personal details, and never how a gap could be misused.
- Do not approve, merge, or enqueue anything. Touch no other branch, issue, or pull request. Do not wait for CI, do not subscribe, and do not schedule a later visit.

## 5. Report

Your last message, under 900 characters: each pull request with its head commit and its size, what you decided, what is left out and why, and any fault you saw in other code.
