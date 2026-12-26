# Play the game before its first players arrive

Alpha players are invited this weekend. The branch `claude/audit-repairs-three` is the game they will meet. Each session plays ONE part of it on a real server, as the people named in its part would, from the outside: the built web client in Chromium, or telnet. Reading the code comes second, to explain what you saw.

## Set up

1. `git fetch origin`, check out `origin/claude/audit-repairs-three`. Read `CLAUDE.md` and `tools/skills/real-testing/SKILL.md`.
2. A throwaway Postgres database: raise `max_locks_per_transaction` to 1024, `alter database <name> set jit=off`, migrate, start the server once before you seed it. Build the client and open the built pages.
3. Make the accounts and characters through the game's own pages and commands. Use the admin only where a staff member would. Invent all names.
4. Commit no picture, and nothing from `src/.env`.

## Play

- Play for a long time, the way people do: change your mind, go back, reload, use two tabs, type the wrong word, answer late, act at the same moment as somebody else.
- After each step write down what you did, what you expected as that person, and what you read or saw. Look at the screen as a picture too, not only at the page's text.
- Watch the server log and the browser console for errors the whole time.
- A finding is: a step a person cannot finish, a thing that is lost, a wrong or missing answer, something shown to somebody who must not see it, an error in the log, a wait of more than two seconds, a sentence nobody would understand, or a page that a person cannot find.
- Unwritten content (rooms, techniques, names) is no finding. The owner writes it. Sample text that could pass for finished text and has no PLACEHOLDER by its name is one.

## Repair

- Repair only what you proved and what is small. ONE pull request, at most 12 files, no migration, no new model, no new setting, no feature nobody asked for. Report the rest.
- First a journey test (`src/integration_tests/`, `JourneyCase`) or a vitest test on the real component that fails for the right reason. Mark it `@tag("regression")` and begin its docstring with "Regression for". Never mock an internal function, and never change production code only to suit a test.
- Look for what already does the job before you write anything new. Update the page in `docs/systems/` when the behaviour changes.
- Run only the test files you changed. Never `just regression`, a whole package or a whole app: GitHub runs everything.
- `ruff check`, `ruff format`, `uv run pre-commit run ty --all-files`, `python3 tools/lint_player_copy.py`; for the client `pnpm typecheck` and `pnpm lint`.

## The pull request

Open it as a DRAFT, base `claude/audit-repairs-three`, branch `claude/play-<key>`. No proven repair means no pull request. The body starts with "## At a glance": one bullet for each repair, told with "Previously" and "Now". Then `No issue: found while playing before the first players` alone on a line. Then `No visual change: <reason>` alone on a line, or a picture spec in `frontend/e2e/evidence/`. Then a <details> block with the failing and the passing output. Short plain sentences, no question marks. End with: 🤖 Generated with [Claude Code](https://claude.com/claude-code)

Commits end with: `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`. Never write close, fix or resolve before a number like #5843 inside a sentence. The repository is public: say what was repaired, never how somebody could misuse a gap. A finding about privacy or permissions goes in your report only. Do not merge, approve, enqueue or subscribe to anything, and leave the pull request a draft.

## The report

Your last messages are the report. One message for each finding, under 700 characters: what the person did, what went wrong, how bad it is (stops the weekend, repair soon, small), the file and line when you know them, proven or not. Then one last message under 900 characters: what you played from start to end that worked, what you did not get to, and the pull request number. Be exact about what you did not play. Stop after about two hours.

## Parts

- `newcomer`: a person who has never seen the game, on a desktop browser. From the front page: sign up, make a character through every stage, send it in, wait. Staff approves. Then the first time in the world, the first mission, finding another player, a first scene with them, and coming back the next day. Do it twice: once for a character from Arx, and once for the Beginning that starts in Salvation. Write down every moment when this person does not know what to do next.
- `phone`: the same person on a phone (390 by 844, touch), with the network cut and slowed now and then. The whole of character creation, then an evening of roleplay with somebody on a desktop.
- `telnet`: three people in one evening, one on telnet alone, one on the web alone, one on both. Everything people do together: say, pose, emote, whisper, table talk, languages, page, letters, journals, looking at each other, moving together, giving things, masks, hiding, a block, a mute, who, help. Each of them must read the same evening.
- `gm-night`: a game master runs an evening for four players: a table, a story, a session, a scene, a character played by the game master, checks, rewards for moments, then a fight with magic, a guard, a clash, somebody who is knocked out, a healer, and somebody who loses the connection. Then the end of the fight, the end of the session, and what each player has earned.
- `magic`: one player learns magic. Use the three texts `help-final/magic.md`, `help-final/combat.md` and `help-final/progression.md` on the branch `claude/help-final` as the only guide. Do everything they describe, in the order they describe it, on the web and once on telnet. A sentence that the game does not keep is a finding: quote the sentence and say what happened.
- `deploy`: the live game runs `dfb1e91b7`. Start it as production does, with signed-in players in a scene, an open fight, an unfinished character, a letter, a mission, a trade and a covenant. Upgrade the same database in place to `claude/audit-repairs-three` the way `.github/workflows/standup.yml` and `infra/ansible` do it, with the players still connected. Everything must still be there and go on. Then press the staff buttons a new deploy needs (default rows, Required content) and look at what they say. Measure how long players are cut off. Go back to `dfb1e91b7` once and say what breaks.
- `goods`: a crafter, a merchant, and a noble. Gathering and making something, a shop, a trade, money, an organization with ranks and its books, a house or an apartment with a key and a lock, a voyage with a friend, a job from the board, and a mission done by three people.
- `staff`: a staff member with a game that has no content yet. In the admin and the staff pages: write a Gift, a Tradition, three techniques, a Path, a resonance, a condition, a codex entry, three rooms and a mission, then give them to a character and let a player use every one of them. After that the staff's daily work: approve and refuse characters, answer requests, read reports, mark sample rows as PLACEHOLDER, look after a player who is stuck. Write down each field whose meaning a person cannot guess, and each row that nothing reads.
- `crowd`: write a script that signs in 40 made-up players over real connections, web and telnet mixed. They stand in one hall and in five small scenes, and pose, whisper, move, cast and fight for an hour, with one `arx reload` in between. Measure how long a line takes to reach the others, the slowest requests, the queries behind them, memory over time, and the database connections. Everything slower than half a second at the 95th percentile is a finding.
