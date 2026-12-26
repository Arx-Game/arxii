# Read every line that the server says to a player

A player on telnet, or on the web, reads thousands of short lines that the server writes: answers to commands, refusals, notices, and the help of each command. Many were written quickly. Each session takes one part, reads every one of its lines, and rewrites the poor ones.

The goal is modest. A line must be understood at the first read, and it must not sound as if a machine wrote it. It need not be beautiful. The owner writes the beautiful ones.

## Find the lines

1. `git fetch origin`, make your branch from `origin/claude/audit-repairs-three`. Read `CLAUDE.md`, `tools/agents/player-copy-reviewer.md`, and `tools/agents/plain-prose-reviewer.md`.
2. `tools/player_copy.py` finds the lines: `extract(source, path)` gives them with their file and line, and `is_player_facing_path(path)` says which files count. Write a small script outside the repository that lists all lines of your part.
3. The tool misses some. Read your files too for `ValidationError(...)`, `{"detail": ...}`, `_MSG...` and `_ERR...` constants, and lines built from parts.

## Judge each line

A line is poor when:
- a new player would have to read it twice, or it uses a code word, a field name, or a database number;
- it says a rule is broken and not which rule, or not what is allowed;
- it has a dash or a semicolon between two thoughts, a middle dot, or a clause tacked on after a comma;
- a thing or an idea acts like a person ("Your resolve answers the call");
- it praises, comforts, advises, or repeats what the player just did;
- it sounds like a service desk ("Please try again later", "Unable to process");
- it says "not" to look clever ("Not a request, a command").

A line that is plain and right stays exactly as it is, also when you would have said it another way. Expect to change a third of the lines or fewer.

## Rewrite

- Short, complete, ordinary sentences. Say who did what. A refusal says the rule and then what is allowed.
- A comma before "and" in a list of three or more. Names in quotation marks only where the line already does so.
- What the line tells the player stays the same. Keep each variable in it. Nothing new, and no hint at something the player is not told now. A refusal that hides a reason on purpose (a block, a mask, somebody hidden) must go on hiding it.
- A line that several commands share is changed in its one place. Never write a special version of a shared line.
- The help of a command: its first sentence says what the command is for. Then only what a player needs. Check each sentence against the code.
- Leave alone: text that only staff or game masters read, model fields, migrations, seeds, everything a comment calls approved or ruled, and the word PLACEHOLDER in rows.

## Check

- Search `src`, `frontend/src` and `frontend/e2e` for the old words of each line you change. Tests and pages that quote them change too. A page that matches on a server line is a warning: report it.
- Run the test files that you changed, and those that quote your lines. Never a whole app.
- `python3 tools/lint_player_copy.py` prints the numbers for `tools/player_copy_baseline.txt`: set them at the end. Then `ruff check`, `ruff format`, `uv run pre-commit run ty --all-files`.
- Read your own new lines once more, an hour later in mind, as a player who has never seen the code.

## The pull request

One DRAFT pull request, base `claude/audit-repairs-three`, branch `claude/text-<key>`. At most 45 files. When more files need a change, take the lines that players meet most often and list the rest in your report. The body starts with "## At a glance" (how many lines you read, how many you changed, three examples told with "Previously" and "Now"). Then `No issue: plain English for the lines the server writes` alone on a line, and `No visual change: only words that the server writes` alone on a line. Then a <details> block with a table of ALL changes: the file, the old line, the new line. End with: 🤖 Generated with [Claude Code](https://claude.com/claude-code)

Commits end with: `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`. No question marks in the body. Never write close, fix or resolve before a number like #5843 inside a sentence. Do not merge, approve, enqueue or subscribe to anything, and leave the pull request a draft. When GitHub's tests are done, repair what is red.

## The report

Your last message, under 700 characters: the pull request number, lines read and changed, files you did not get to, and any line that says something untrue about the game.

## Parts

- `commands-1`: the files of `src/commands` whose name starts with a to l, and `src/commands/evennia_overrides`
- `commands-2`: the other files of `src/commands`
- `actions-1`: the files of `src/actions` whose name starts with a to c
- `actions-2`: the files of `src/actions` whose name starts with d to m
- `actions-3`: the other files of `src/actions`
- `world-magic`: `src/world/` magic, covenants, worship, pacts, conditions, combat, vitals, standoffs, checks, forms, mechanics
- `world-life`: every other folder of `src/world`, and `src/typeclasses`, `src/flows`, `src/behaviors`, `src/evennia_extensions`
