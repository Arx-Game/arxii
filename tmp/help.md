# Help pages and new player guides: write one complete draft

Arx II is a multiplayer role-playing game that people play in a browser, and by typing on telnet. New players arrive soon. Most of the game works like other games of its kind. Its magic does not, and it has many words of its own. A player who meets "pull a thread" or "kindled" for the first time must be able to look it up, understand it in one reading, and want to try it.

Several writers each write a full set alone. Then a council reads all the sets and votes. The council asks which set a new player understands most easily, and which one makes them want to play. Do not look at another writer's branch.

## What to write

Three files in `help-drafts/<your letter>/`: `magic.md`, `combat.md` and `progression.md`. Each file holds:

1. **A start page.** At most 250 words. It says what this part of the game is, what a player does with it, and what makes it worth doing.
2. **Help entries.** One for each word a player must know. At most 130 words each. A player reads an entry in the middle of a scene, so the first sentence answers the question.
3. **A new player guide.** At most 700 words. Numbered steps that take a player who has just entered the game through their first time: for magic, from what they chose when they made the character to their first cast, their first pull of a thread, and their first kindled resonance. For combat, a first fight from its start to its end. For progression, from the first points earned to the first thing bought and the next step on their Path. Each step says what to press on the web page and what to type on telnet.

Magic is the biggest of the three and needs the most care. It has an entry for each of these at least: magic itself, Durance, Path, Gift, technique, resonance, aura and affinity, Primum, anima, thread, pulling a thread, kindled resonance, burning resonance, control, casting, Soul Tether, Sineater, and corruption. Look for what else a player meets and cannot guess. Decide the order in which a new player should read them, and put them in that order.

Write each entry in this form, and nothing else around it:

```
### <Name>
Aliases: <other words a player may type, separated by commas>
Mouse-over: <one sentence, at most 140 characters>

<the text, in plain paragraphs>
```

The text is shown as plain paragraphs on the web and on telnet. No bold, no lists, no links, no headings inside an entry. The guides may have numbered steps.

Add `help-drafts/<your letter>/README.md`, at most 200 words: the order of reading you chose and why, and any fact in the documents that turned out wrong.

## The facts

- The code is right and the documents are hints. Check every claim in the code before you write it. A help page that is wrong is worse than none.
- Start with `src/world/magic/AGENT_GLOSSARY.md`, and the same file in `combat`, `covenants`, `progression`, `classes`, `conditions`, `fatigue` and `checks`. Then read `docs/systems/help.md`, and the parts you need of `magic.md`, `COMBAT_DEFENSES.md`, `progression.md`, `covenants.md` and `fatigue.md` in `docs/systems/`. `magic.md` is very long: list its headings first and read only what you need. The words the page shows are in `frontend/src/magic`, `frontend/src/combat`, `frontend/src/progression` and `frontend/src/character-creation`. The typed commands are in `src/commands`.
- Take each typed line from the command's own usage, and each button from the page's own text.
- Give no number that staff can change, such as a cost, a chance or a cap. Say what makes it higher or lower.
- Name no particular Gift, technique, Tradition or person of the world: they are still being written. Invent a player's character for an example when an example helps.
- When the code does not do something yet, leave it out.

## What must come across

- A character is weak without magic and dangerous with it. Burning resonance is how somebody becomes strong. A player who saves it all is playing on the hardest setting.
- Resonance is always a feeling or a drive, never an element. It is "in their aura". They do not "hold" it.
- Primal resonance comes from what the character feels and goes through. Celestial comes from the gratitude of people they help. Abyssal comes from the suffering they cause.
- Magic offers more power for less control, and it means the price.
- Other people make a character stronger: threads tie them to somebody or something, and a covenant fights together.
- What to do comes before how it works.

## How to write

- Plain English that nobody has to read twice. Short complete sentences. One idea in each. A person does something in each sentence: "You pull a thread", never "The pull draws on the bond".
- Say a new word once, say at once what it means, and use only that word for it afterwards.
- Concrete before general. One small example is worth more than three rules.
- Warm and direct, as a friend who has played for a while would say it. It is about the game, so "you" is the player and "your character" is the character.
- No dash as punctuation, no semicolon, no "not just X but Y", no groups of three for the sound of it, no slogans, no riddles, no praise for the game. Read `tools/skills/deslop/SKILL.md` for the rest. Use the Oxford comma.
- Do not sound mysterious. The magic is strange enough when it is said plainly.

## Have it reviewed before you hand it in

Give each finished file to a fresh reviewer agent that has not seen your work. Its instructions are `tools/agents/plain-prose-reviewer.md`. Ask it two more things: what a person who has never played would still not understand, and which sentence sounds as if a machine wrote it. Repair what it finds and have the changed file read once more by another fresh agent. When you cannot start agents, do both passes yourself, a sentence at a time, and say so in the README. Run `python3 tools/hooks/prose_complexity.py <file>` on each file as well.

## Hand it in

Branch `claude/help-draft-<your letter>` from `origin/main`. Commit only the four files, with this last line in the message: `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`. Push the branch. Do NOT open a pull request, an issue or a comment. The repository is public, so write nothing in it about these instructions beyond the four files.

Your last message is the report, under 500 characters: the branch, its head commit, the number of entries in each file, and what you were not sure of.
