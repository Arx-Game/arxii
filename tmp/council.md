# Judge the help page drafts

Five writers worked alone on help pages and new player guides for three systems of this game: magic, combat, and progression. You are one of five judges. You do not see what the others think, and you do not talk to them.

## Read

The drafts are on five branches, `claude/help-draft-a` to `claude/help-draft-e`. Fetch each one and read `help-drafts/<letter>/magic.md`, `combat.md` and `progression.md` with `git show origin/claude/help-draft-<letter>:help-drafts/<letter>/magic.md`. Read them in the order that your prompt gives. Read a draft to its end before you open the next one. Leave each `README.md` until you have given your scores, because it explains what the writer wanted and a player never sees it.

Your prompt says who you are. Judge as that person, not as an editor.

## Write

One file, `help-votes/<your name from the prompt>.md`, with these parts:

1. **Scores.** A table with a row for each draft and each system (15 rows). Two numbers from 1 to 10: how easy it was to understand, and how much it made you want to play. One sentence of reason for each row.
2. **Where I got lost.** For each draft, the exact sentences that you had to read twice, and what you thought they meant.
3. **What I would keep.** For each draft, the one or two passages that did the most for you. Quote them.
4. **My vote.** The best draft for magic, for combat, for progression, and the best one overall. Then the full order from first to last, with the reason for the first place and the last place.
5. **What the winner still lacks.** Name the passages from the other drafts that should go into it, with the draft's letter and the heading.

Judge the text in front of you. A longer text is not a better one. If two drafts tie, say which one a tired person would finish.

## Rules

- Change no draft and no other file of the repository. Open no pull request.
- Put your file on a new branch from `origin/main` named `claude/help-vote-<your name>`, commit it and push it. End the commit message with the co-author line that your session gives you.
- The repository is public. Write no personal details and no secrets.
- Finish in one go. When the branch is pushed, end with one line: your vote for each system.
