# Help pages: make the final text from the winning draft

Five writers wrote help pages and new player guides alone. Five judges voted. Draft b won, and draft c came second because it is a third shorter and can be read when skimmed. You make one final set from them.

## What to read first

- The writers' rules: `git fetch origin claude/audit-brief` and `git show FETCH_HEAD:tmp/help.md`. The sections "What to write", "The facts", "What must come across" and "How to write" hold for you too.
- The drafts: branches `claude/help-draft-a` to `claude/help-draft-e`, in `help-drafts/<letter>/`.
- The votes: branches `claude/help-vote-facts`, `-newcomer`, `-oldhand`, `-phone` and `-plainvoice`, in `help-votes/<name>.md`. Read all five to the end.

## What to make

`help-final/magic.md`, `help-final/combat.md` and `help-final/progression.md`, in the same form as the drafts: a start page, the entries, and a new player guide.

1. Start from draft b. Keep its one character, Tessaly, and the people around her. The judges cared about the game through her.
2. Make it shorter. Draft b has about 13,300 words. Aim for 10,000 in all three files together, new entries included. Cut what is said twice first, then an example that repeats a rule the text already made clear. A start page works when somebody reads only the first line of each paragraph.
3. Repair every sentence of draft b that the facts vote lists under "What is wrong". Check each repair in the code yourself.
4. Rewrite or cut every sentence that a judge quotes from draft b under "Where I got lost" and in the plainvoice list for draft b.
5. Add what the judges miss in draft b, in the voice of draft b and with the facts checked: passive actions, Standoff, Fighting style, Mark a foe, Thread perk, a boss and its wall, Break Free, Succor, where exactly a skill stops, the three things a new level needs, Consider on the web page, what anima does not block, and that a scene which is not saved pays nothing. Take nothing from another draft that the facts vote calls wrong.
6. Explain a word before the first sentence that needs it, in every file, since a player may open combat first.
7. The page names its own parts. Take each button, panel and menu name from the code, and give the way to it from where the player stands. A page with no link in the menu gets its address.

Where a promise depends on rows that staff write (the facts vote lists them), write the sentence so that it stays true without them, or leave the detail out.

## Have it read by fresh eyes

When the three files are finished, start four agents that have not seen your work. Give each the files and one task:

- a player who has never played a text game: what do these words mean to you, where did you stop (use Haiku);
- the plain English reviewer, with the instructions in `tools/agents/plain-prose-reviewer.md`: every sentence that needs a second reading (use Sonnet);
- a reader who closes a page when a machine seems to have written it: quote each sentence that gives that away, such as a slogan, a pose of mystery, a list of three for its sound, a sentence that tells the reader what to feel (use Sonnet);
- a fact checker: check every statement, every typed line and every button name against the code on `main` (use Opus).

Repair what they find. Then give only the changed sentences, with the paragraph around each, to one more fresh reader. Repair again. Run `python3 tools/hooks/prose_complexity.py <file>` on each file.

## Hand it in

Branch `claude/help-final` from `origin/main`. Commit only the three files, with this last line in the message: `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`. Push the branch. Do NOT open a pull request, an issue or a comment. The repository is public, so write nothing in it beyond the three files.

Your last message is the report, under 800 characters: the head commit, the number of entries and words in each file, what the four readers still disliked, and every statement you could not check.
