# Read every line that a player sees on the web pages

The web client has several thousand short texts: headings, buttons, hints, empty lists, notices, and error lines. Many were written quickly, and some sound as if a machine wrote them. Players who dislike that leave at the first page. Each session takes one part, reads every one of its texts, and mends the poor ones.

The goal is modest. A text must be understood at the first read, and it must not sound as if a machine wrote it. It need not be beautiful. The owner writes the beautiful ones.

## Find the texts

1. `git fetch origin`, make your branch from `origin/claude/audit-repairs-three`. Read `CLAUDE.md`, `tools/agents/player-copy-reviewer.md`, `tools/agents/overexplaining-copy-reviewer.md`, and `tools/agents/plain-prose-reviewer.md`.
2. `tools/player_copy.py` finds many of them: `extract(source, path)` gives them with their file and line, and `is_player_facing_path(path)` says which files count. Write a small script outside the repository that lists all texts of your part. Read the files themselves too, for lines built from parts and for `toast(...)`, `aria-label`, `title`, and `placeholder`.
3. Look at the pages. Build the client, start a real server on a throwaway Postgres database with `jit` off and made-up characters, and open the pages of your part at a desktop width and at a phone width. A text that is fine in the file can be a repeat of the heading right above it.

## First take away

Most poor texts should go, not be reworded. Remove a text when:
- it tells the reader what the screen already shows ("Only you can see this", "Here you can manage your items");
- it is a second title or a caption that says the title again;
- it explains how a button works that already says what it does;
- it is an empty list that teaches, praises, or jokes. A plain "No journals yet." stays.

Never remove a price, a risk, a rule that cannot be seen elsewhere, a warning before something that cannot be undone, or who will be able to read what somebody writes.

## Then mend what is left

A text is poor when a new player would have to read it twice, when it uses a code word, a field name, or a database number, when an idea acts like a person, when it sounds like a service desk, or when it has a dash, a semicolon, or a middle dot between two thoughts.

- Short, complete, ordinary sentences. A comma before "and" in a list of three or more.
- Labels are plain nouns or verbs, without "you" ("Owned", not "You own"), without commas, and without a middle dot. A level reads "Depth 1/3". A cost reads "Cost: 6 mental fatigue" and stands before the button that pays it.
- A refusal says the rule and then what is allowed.
- What the text tells the player stays the same. Nothing new. A text that hides a reason on purpose (a block, a mask, somebody hidden) must go on hiding it.
- A text that several pages share is changed in its one place.
- Text that is plain and right stays exactly as it is, also when you would have said it another way.
- Leave alone: pages that only staff or game masters open, texts that come from the server or the database, everything a comment calls approved or ruled, colours, fonts, and layout.

## Check

- Search `frontend/src`, `frontend/e2e`, and `src` for the old words of each text you change. Tests that quote them change too.
- Run `pnpm vitest run` for the folders you changed, never the whole client. Then `pnpm typecheck`, `pnpm lint`, and `python3 tools/lint_player_copy.py`, which prints the numbers for `tools/player_copy_baseline.txt`: set them at the end.
- Open each changed page again and read it as a player who has never seen the code.

## The pull request

One DRAFT pull request, base `claude/audit-repairs-three`, branch `claude/pages-<key>`. At most 45 files. When more files need a change, take the texts that players meet first and most often, and list the rest in your report. The body starts with "## At a glance" (how many texts you read, removed, and changed, and three examples told with "Previously" and "Now"). Then `No issue: plain English for the texts of the web pages` alone on a line, and `No visual change: only words` alone on a line. Then a <details> block with a table of ALL changes: the file, the old text, the new text or "removed". End with: 🤖 Generated with [Claude Code](https://claude.com/claude-code)

Commits end with: `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`. No pictures in git. No question marks in the body. Never write close, fix or resolve before a number like #5843 inside a sentence. Do not merge, approve, enqueue or subscribe to anything, and leave the pull request a draft. When GitHub's tests are done, repair what is red.

## The report

Your last message, under 700 characters: the pull request number, texts read, removed and changed, folders you did not get to, and any text that says something untrue about the game.

## Parts (folders of `frontend/src`)

- `entry`: character-creation, home, account, help, codex, quirks, pantheon, submissions, sheet_update_requests, and the roster and sign-up pages wherever they are
- `play`: game, scenes, actions, narrative, boundaries, consent, checks, hooks, store, components
- `power`: magic, rituals, combat, battles, covenants, worship, progression, conditions
- `life`: character_sheets, inventory, evennia_replacements, tables, missions, journals, events, buildings, orgs, relationships, npc_services, crossover, renown, areas, kinship, market, justice, secrets, missives, and every other folder that players open and no other part names
