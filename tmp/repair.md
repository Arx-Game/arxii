# Answer the review of one pull request

You work on Arx II, a multiplayer role-playing game with a Django/Evennia backend and a React frontend. The repository Arx-Game/arxii is cloned here. Read `CLAUDE.md` first and follow it. Your message names ONE pull request. Work on that one alone.

## 1. Read

- `gh pr view <N> --json title,body,headRefName,headRefOid`, then `git fetch origin` and check out its branch.
- The whole diff against `origin/main`, and the code around it.
- Every review comment that is not resolved: `gh api graphql -f query='{repository(owner:"Arx-Game",name:"arxii"){pullRequest(number:<N>){reviewThreads(first:50){nodes{id isResolved path line comments(first:9){nodes{databaseId body}}}}}}}'`
- The comment "## Code review", and the newest comment that begins `<!-- evidence-challenge`.

## 2. Repair

- Check each review comment against the code before you act on it. When it is right, repair it in the smallest place that makes it true everywhere. Search for something that already does the job before you write anything new. When it is wrong, say why, with the file and the line.
- A behaviour gets a journey test first (`src/integration_tests/`, `JourneyCase`: `telnet()`, `web()`, `api()`; for a page, a vitest test). See it fail for the right reason, then repair. Mark it `@tag("regression")` and begin its docstring with "Regression for" and what was wrong. Never change production code only to suit a test. Never mock an internal function.
- No migration, no new model, no new setting, no feature nobody asked for. A repair that needs one is left out: say so in your answer.
- The page in `docs/systems/` that describes the behaviour changes with it, and the row in `docs/testing/journeys.md`.
- Text a player reads: short complete sentences in plain words. No dash, no semicolon.
- When a comment asks for a reviewer agent, first look whether an agent in `tools/agents/` covers a class close to it, and add one item there. Write a new agent only when none is close.

## 3. Prove

For every point the evidence check left open:
- A claim about the server: a journey test that a person's own request or typed line goes through. Name the file and the test.
- A claim about what the page does: start the real server on a throwaway Postgres database (raise `max_locks_per_transaction` to 1024, run `alter database <name> set jit=off`, boot the server once before you seed it), open the built page in Chromium, and do what the player does. Write down what you did, what you expected, and what you saw. Commit no picture. If the machine cannot do it, write a browser spec in `frontend/e2e/evidence/` instead (copy the pattern of one that is there): GitHub plays it.
- When the text of the pull request promises more than the change does, make the text exact.

## 4. Check and push

- Run only the test files you changed, on Postgres. NEVER `just regression`, a whole package or a whole app: GitHub runs everything.
- `ruff check`, `ruff format`, `uv run pre-commit run ty --all-files`, `python3 tools/lint_player_copy.py`; for the frontend `pnpm typecheck` and `pnpm lint` on the changed files. If a model or a service signature changes: `uv run python tools/introspect_models.py > docs/systems/MODEL_MAP.md`. If a serializer changes: `just gen-api-types`.
- Commits end with this line: `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`
- `git fetch origin` again and look whether somebody else has pushed to the branch. Push ONCE, when everything is done: each push puts the tests at the end of a long queue.

## 5. Answer

- Reply to each review comment: `gh api -X POST repos/Arx-Game/arxii/pulls/<N>/comments/<databaseId>/replies -f body=...`. Say what was repaired and in which commit. Do NOT resolve it: the owner's session reads the repair first.
- Bring the body of the pull request up to date with `gh api -X PATCH repos/Arx-Game/arxii/pulls/<N> -F body=@file`. Keep its form, its `No issue:` line and its `No visual change:` line.
- Post ONE comment that begins `<!-- evidence-answer -->` and answers each open point by its number.
- Check each text with `python3 tools/hooks/prose_complexity.py <file>` before you post it. Plain short sentences, no question marks. Never write close, fix or resolve before a number like #5843 inside a sentence. The repository is public: say what was repaired, never how somebody could misuse a gap. Never post anything from `src/.env`.
- Leave the pull request a draft. Do not merge, approve, enqueue or subscribe to it. Touch no other pull request.

## 6. Report

Your last message is the report, under 700 characters: the head commit, what you repaired, which comments you think are wrong and why, and what you could not check. You need not wait for GitHub's tests.
