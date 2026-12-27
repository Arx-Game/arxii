# Repairs from the first evening, 27 December, evening

Read `tmp/finish.md` on the branch `claude/audit-brief` first: `git fetch origin claude/audit-brief`, then `git show origin/claude/audit-brief:tmp/finish.md`. Everything in it holds here, with these changes:

- There is no paused branch. Your clone's `origin/main` is days old: run `git fetch origin main` first, then start your branch from it. Your pull request has the base `main`, unless your part says otherwise.
- The faults are in `tmp/first-evening.md` on the branch `claude/first-evening-findings`: `git fetch origin claude/first-evening-findings`, then `git show origin/claude/first-evening-findings:tmp/first-evening.md`. Your part names them by number. Prove each one yourself before you repair it. If it is not a fault, say why and leave it.
- One pull request, at most 15 files. No migration, no new model, no new setting. Start with the smallest change that repairs the cause, in the one place that owns it.
- Faults are repaired, not filed. The body gets the line `No issue: <reason>`.
- A regression test is written first, seen failing on the old code, and has `@tag("regression")` (Python) and a docstring or comment that begins `Regression for #<your pull request's number>.` Paste the failure and the pass into the body.
- A fix for a fault that is in `main` also extends the reviewer agent in `tools/agents/` whose class it belongs to, by a few lines.
- A line that a player reads is a short full sentence in plain words, with no question mark. It names nothing that only the code knows. A fresh subagent reads `tools/agents/plain-prose-reviewer.md` and checks each new line. List the new lines in the body.
- A change on a screen has a picture spec in `frontend/e2e/evidence/`, for a desktop and, where your part says so, for a phone of 390 by 844.
- Run `tools/agents/lean-diff-reviewer.md` on your diff with a fresh subagent and act on its verdict.
- Do not write "the owner decided" or name a person for a choice that you or this brief made.
- When GitHub's tests are done, read what is red and repair it, if your session is still running. The queue there is long today. Never end your turn to wait. Write the pull request for somebody who goes on from it.

Your message names ONE of the parts below. Other sessions build the other parts at the same time, so stay inside yours.

## fight-page

Findings 1, 9 and 10. Branch `claude/fight-page`. Title: "Bug fix: the fight page works on a phone, and shows who is ready".

1. **Finding 1.** The round button (`.play-action-fab` in `frontend/src/index.css`) covers Send on a phone. On a desktop it also covers controls and numbers in the fight panel. It must cover no control that a player presses, at either size. If the composer already offers what the button opens, the button can give way there. The live game has no room with positions yet, so every fight there shows an empty black map (`CombatMainMap` in `GamePage.tsx` and in `SceneDetailPage.tsx`). Without positions there is no map.
2. **Finding 9.** Look at how a technique is declared from the same panel, and let Strike work the same way. One press less is better than a sentence that explains the second press.
3. **Finding 10.** The page counts who has acted from `current_round_actions`, which holds only the viewer's own. The server adds who is ready, for each participant, and nothing about what they chose. Look first for a field that already says it. Run `just gen-api-types` when a serializer changes.

Pictures: a phone and a desktop, in a fight with and without positions.

## fight-on-telnet

Findings 2, 3 and 16. Branch `claude/fight-on-telnet`. Title: "Bug fix: telnet players hear that a fight has begun". For somebody who plays on telnet alone.

1. **Finding 2.** Tell each person in the fight when it begins, when each round opens, and when somebody accepts their duel. Every round of every fight opens in `begin_declaration_phase`, and `accept_challenge` accepts every duel, so there is one place for each. Look at how telnet already hears of a round's results, and use the same way. The page shows all of this already, so a web player gets no second line in the story.
2. **Finding 3.** A player who writes while unconscious must see their own line, as the room does. Find out why it is lost. Do not change who may speak or pose.
3. **Finding 16.** Prove when a beaten opponent leaves the room. During the fight, `look` should not show a beaten opponent as if nothing had happened. After the fight its body should be gone. Repair only what you can prove.

## plain-lines

Findings 5, 12, 14 and 17. Branch `claude/plain-lines`. Title: "Bug fix: checks and knockouts read as plain words". No change on a screen beyond the words.

1. **Finding 5.** `Consequence.label` is a lookup key as well as a text, so stored data stays as it is. One place turns the label into what a reader sees, and all readers use it: `world/checks/announce.py`, `world/checks/text.py`, `world/checks/serializers.py`, `world/combat/interaction_services.py`, `world/combat/services/detonation.py`, `world/combat/services/rounds/clash.py`, and any other that you find. The code's own seeds write labels such as `knocked_out_cold`, `shrug_it_off`, `lasting_ache`, `companion_stay_incapacitated` and `no_effect`: search for all of them in `src/world/**/seeds*.py`. Each gets plain words. `no_effect` shows nothing. A label that staff wrote in words is shown as they wrote it. #5971 (merged) did the same for vow perks and journal lines, so read it first and reuse what it built.
2. **Finding 12.** `_already_named` in `world/scenes/line_rendering.py` also accepts the first name alone, when it is a whole word. Every reader of a pose goes through this file: check that telnet, the page, and the stored line agree. A mask's name counts only while the mask is worn, and the line must never give away the name behind it.
3. **Finding 14.** `actions/errors.py` already has a refusal that lists the choices ("Choices: A, B, and C."). `speak` uses it, with the languages that the character knows.
4. **Finding 17.** The status line ends with one full stop, also where the condition's own text ends with one.

## first-steps

Findings 6, 7, 8 and 11. Branch `claude/first-steps`. Title: "Bug fix: a new player finds the way into the world". A phone picture for each screen too.

1. **Finding 7.** `GameWindow.tsx` shows "Choose a character to enter the world." The page then offers a button for each character that the account can play, and it does what the picture of the character at the top does. Use the same code. One character needs no choice, but the player still presses the button.
2. **Finding 8.** The cause is probably in the hook that sends an action (`useGameSocket.ts`): with no connection it does nothing and says nothing. Repair it there, so that every page that sends an action through it says that the player must enter the world first. Check which pages use it and name them in the body.
3. **Finding 6.** A player who gets an item from a GM is told, and an open Items panel shows it. Look at how `give` tells the receiver, and use the same way. The line does not say who gave it.
4. **Finding 11.** The note on a character that was sent back is the first thing on the page.

## gm-tools

Finding 15. Branch `claude/gm-tools`, started from `origin/claude/first-evening-pages` (pull request #5993) and with that branch as its base, or from `main` when #5993 is merged. Title: "Bug fix: a GM sees only the tools that will accept them".

The GM tools on a scene's page (`GMAdjudicationPanel.tsx`) show every tab to everybody who may run the scene. Several of the actions behind them ask for more: a Senior GM, or the GM of the scene in place of its owner. Such a tab always refuses. The fight's own GM tab has the same fault for a player who started the scene. #5993 repaired one case by hand, for Award on an ended scene.

The server knows the answer already, because each action has its prerequisites. Look first for what already tells a page which actions a character may use now, and let it answer for these tools. The page then shows only the tabs that would be accepted, and no panel when there are none. Do not write the GM levels a second time in the page. Replace the case by hand in #5993 if your answer covers it. No permission rule changes.

Pictures: the tools of a Junior GM, a Senior GM, and a player who started the scene.

## Report

Your last message, under 1,100 characters: the pull request with its head commit and size, what you decided, what you left out and why, and any fault you saw in other code. A fault about privacy or permissions goes only there, never in public text.
