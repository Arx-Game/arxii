# Review evidence

- Reviewed revision: `bab2de1353877584d0d866657c67dae15df59f95`
- Reviewer: `demo-fidelity-reviewer` (local agent pass, vision comparison of committed screenshots against the demo source)
- Reviewer verdict: FAIL
- Application/build identity: the worktree for #5436 at the revision above, run by `just shot --spec e2e/evidence/fight-healing-5436.spec.ts` (screenshot run stamp 20261207T174803Z), a live Django server and the real Vite bundle, database `rt_5436` seeded by `integration_tests.live_seeds.seed_fight_healing_spec()`
- Environment: devcontainer (Linux, WSL2), Chromium driven by Playwright, no mocked `/api/**`; the reviewer started no server and no browser and read the pictures the coordinator's run produced
- Viewports/themes: Screen 1 at 1500 x 1300 and Screen 2 at 1440 x 1000, both in the light theme. The dark theme was not rendered. The demo draws its stages on the game's dark palette
- Approved design: https://claude.ai/artifact/R8qKHXv5eu2fXLvQKXAHRH (issue #5436 spec block, "Demo"); compared through its HTML source `/tmp/claude-1000/s/863633510820/scratchpad/5436-demo.html`, which the coordinator names as the source of that artifact. The hosted artifact was not re-fetched in this pass
- Visual review: completed for Screens 1 and 2 by comparing the six committed screenshots with the demo's markup, styles and sample data. Screen 3 (telnet) and Screen 4 (rows) were compared against code and journeys, because they have no pixels
- Visual verdict: FAIL
- Screenshots: ![Screen 1, the wound list opened under the target](docs/pr-evidence/5436-fight-healing-demo-fidelity/screen1-wound-list-opened.png) ![Screen 1, the round 1 injuries row picked](docs/pr-evidence/5436-fight-healing-demo-fidelity/screen1-wound-round-1-picked.png) ![Screen 1, after Submit declarations](docs/pr-evidence/5436-fight-healing-demo-fidelity/screen1-heal-declared.png) ![Screen 1, the pick kept after a reload](docs/pr-evidence/5436-fight-healing-demo-fidelity/screen1-wound-round-1-kept-after-reload.png) ![Screen 2, the persona menu offering Treat](docs/pr-evidence/5436-fight-healing-demo-fidelity/screen2-persona-menu-treat.png) ![Screen 2, the Treat dialog with one row per wound](docs/pr-evidence/5436-fight-healing-demo-fidelity/screen2-treat-dialog-wounds.png)
- Comparison notes: see "Screen by screen" below. Content, order, figures and the hidden condition name match the demo. The build departs from the demo in four ways that no ruling or spec line covers (findings F1 to F4)
- Tested interactions: the spec `frontend/e2e/evidence/fight-healing-5436.spec.ts` picks the healing technique and then the ally and reads the wound list (four rows, the fourth disabled); checks that the row a bare heal mends is shown as picked; picks the round 1 injuries row; clicks Submit declarations and waits for the ready badge; reloads and checks that picking the technique and ally again shows the round 1 row still picked; signed in as a scene participant it opens the persona menu, chooses Treat and reads the dialog rows. The reviewer did not repeat any interaction
- Fixture/live boundary: live server, live API and the real React bundle. Fixture: the fight, the four wounds (45, 41, 21 and 8 damage) and the two logins are seeded rows; the round is never resolved, so no heal's amount was observed in a browser (the journeys cover resolution). Telnet and the rows the fight writes were read from code and `src/integration_tests/test_fight_wounds_journeys.py`, not run
- Overall outcome: FAIL

## Approved-design reference

The demo is the page the issue #5436 spec names as approved. Where it disagrees with the build, the demo wins unless a ruling overrides it. The rulings the coordinator named as approved deviations were applied and are not reported as findings: the default pick is the wound with the most left to heal (not the first row), no amber "fading" tier, the sub-line reads "Round N · Size N", the caption under Screen 1 is left out under the no-overexplaining-copy rule, and the picker label reads "Wound to mend". The spec's own decision 3 (placeholder wording) and its rule that a wound never shows its condition's name also apply.

## Screen by screen

### Screen 1: the turn panel, a heal aimed at an ally opens the ally's wounds

What the demo shows: under the target, a label "Wound to mend" and four rows. Each row has a radio dot at the left, a name, a sub-line, and at the right a bold number over the words "can still heal". A bar under each row shows the part still healable. The picked row has a teal border and a filled dot. The last row is dimmed, reads "Heals next round" and its bar is empty. Inside the card, under the list, one line reads "A better roll mends more, up to the amount shown. Each healer gets one try at each wound." A "Declare" button closes the card.

What the build renders (`screen1-wound-list-opened.png`): the panel "Your Turn: Round 3" shows the wound list under the ally chips, headed "WOUND TO MEND". Rows read "Major wound / Round 2 · Size 45 / Can still heal 33", "Major wound / Round 2 · Size 41 / Can still heal 30", "Round 1 injuries / Round 1 · Size 21 / Can still heal 14" and "Round 3 injuries / Round 3 · Size 8 / Heals next round". The figures are the demo's figures. The first row has a teal border and ring. Picking the round 1 row moves the ring to it (`screen1-wound-round-1-picked.png`), and after a reload the round 1 row is still picked (`screen1-wound-round-1-kept-after-reload.png`). No condition name appears.

Differences:

- F1 (defect). The fourth row's bar is drawn about 75 percent full although the row says "Heals next round". The demo draws it empty. `woundHealablePercent` in `frontend/src/vitals/woundLabels.ts:32` divides `healable_left` by `damage_taken`, and the server returns the wound's share (6 of 8) for a minor wound still filling (`healable_left` in `src/world/vitals/wounds.py`, which does not look at `is_filling`). A reader sees a bar that says six can be healed beside text that says none can.
- F2 (defect). In the right-hand rail the amount is one line, "Can still heal 33", in normal weight, beside the name. It takes so much width that the name and sub-line wrap: "Round 2 ·" ends a line with a dangling dot and "Size 45" falls to the next, and "Round 1 injuries" breaks over two lines. The demo stacks the amount at the right as a bold number over a small "can still heal" label, which leaves the left column room for the name and the sub-line on one line. `frontend/src/vitals/components/WoundFigures.tsx` lays the amount out inline. The treat dialog is wide enough and does not wrap.
- F3 (defect or scope question). The demo's radio dot at the left of each row is not built; the picked row is shown by its border and ring alone. The pick is still readable in the screenshots. The demo's dot makes the list read as one-of-many; whether the border suffices is the maintainer's call.
- F4 (scope question). The demo's in-card line "A better roll mends more, up to the amount shown. Each healer gets one try at each wound." is not rendered anywhere (searched `frontend/src` for "better roll" and "one try": no match). The coordinator's approved deviation names the caption under the stage, which is a different sentence. The `frontend/CLAUDE.md` copy rule bans a help sentence beside a control, and it also keeps "bare costs and limits"; "one try per healer per wound" is a limit. No ruling in the issue says which applies.
- N1 (informational). The picker uses the theme's card tokens, so the rows are white in the light theme where the demo stage is dark. `frontend/CLAUDE.md` requires theme tokens with `dark:` variants, so this departure from the demo's fixed dark stage is correct. The dark theme was not shot, so the teal on dark was not seen.
- N2 (informational, evidence quality). In `screen1-wound-list-opened.png` the fourth row is cut off at the bottom of the rail and the round combat button covers part of "Heals next round". The Declare control is not in any picture next to the list. `screen1-heal-declared.png` shows the rail scrolled to Effort and Cost with "Submit declarations" greyed out; neither the ready badge the spec waits for nor the wound list in its locked state is visible, so that picture does not by itself show a declared heal.
- The Declare button the demo draws is the host card's existing "Submit declarations" button. This PR does not change it.

Verdict: diverges (F1 and F2 are defects with small fixes; F3 and F4 need a ruling).

### Screen 2: scene treat panel, one row per wound a mending treatment can reach

What the demo shows: a header row "Treat [target] with [First aid]", then the wound list with a radio dot on the picked row, three rows (the round 3 wound is not offered), and one "Offer treatment" button under the list.

What the build renders (`screen2-persona-menu-treat.png`, `screen2-treat-dialog-wounds.png`): the persona menu on Brannoch Vale offers "Treat...". The dialog "Offer treatment to Brannoch Vale" lists three rows, each headed by the treatment name "Field Mend Treatment", then the wound name, "Can still heal 33", "Round 2 · Size 45" and a bar, with an "Offer" button on the right of each row. The three rows read 33, 30 and 14 and the round 3 wound is absent. No condition name shows. The figures and bars match the demo's rows.

Differences:

- F5 (scope question). The demo is a pick-then-offer list with one "Offer treatment" button and one treatment chosen once in the header. The build keeps the existing treat panel's pattern: the treatment name is repeated on every row and each row has its own "Offer" button. The spec's walkthrough item 2 says only "one row per open wound ... as the fight picker does" and does not mention a pick. Both readings cannot stand; the demo wins unless the maintainer says the existing panel's shape stays.
- F3 applies here too: no radio dot, because there is no pick state.
- N3 (informational). The dim overlay in `screen2-treat-dialog-wounds.png` stops partway down the page. This is a full-page capture artifact, not an application fault.

Verdict: matches with noted gaps (F5 needs a ruling).

### Screen 3: telnet, a numbered listing and a heal that names one

What the demo shows: `wounds Guard` prints "Guard's wounds (round 3)" and four numbered lines of the form "1. Major wound, round 2 size 45 can still heal 33", ending "4. Round 3 injuries size 8 heals next round". `cast Mending Touch at Guard wound=3` mends wound 3. A cast with no wound named mends the one with the most left (wound 1).

What the build does (`src/commands/conditions.py` `CmdWounds`, `src/commands/combat.py` `_extract_wound_keyword`; typed through the handler in `src/integration_tests/test_fight_wounds_journeys.py`): `wounds Garrick` prints "Wounds on Garrick:" then "1. Major wound (round 2, size 45, can still heal 33)", "2. Major wound (round 2, size 41, can still heal 30)", "3. Round 1 injuries (round 1, size 21, can still heal 14)" and "4. Round 3 injuries (round 3, size 8, heals next round)". `cast Field Mend at Garrick wound=3` declares the round 1 minor wound and the resolved round mends that wound; a cast with no wound mends the one with the most left. Bad numbers are refused with a message and declare nothing. The same journeys cover who may read the list.

Differences:

- N4 (noted gap). The header and the line shape are worded differently from the demo's monospaced sketch ("Wounds on Garrick:" with no round, and a parenthesised tail where the demo uses aligned columns). Numbers, order, sizes, the shrinking amounts and the "heals next round" wording match. The spec's decision 3 lists only the web strings as approved placeholders, so the telnet header and line shape are the implementer's wording and have not been shown to the maintainer.
- This screen was verified from journeys that type the commands, not from a run by the reviewer.

Verdict: matches with noted gaps.

### Screen 4: what the fight writes

Read from `src/world/vitals/models.py`, `src/world/vitals/wounds.py`, `src/world/combat/models.py`, `src/world/conditions/models.py` and migrations 0148 to 0150. No rows were inspected in a database by the reviewer.

- Wound, kind Minor: `record_minor_damage` creates one row per character, fight and round (a unique constraint enforces it) and adds each later hit's damage to its size. Matches.
- Wound, kind Major: one row per hit that reaches the threshold, with a nullable `condition_instance` that is empty when the wound check passed. Matches.
- Declared heal: `CombatRoundAction.focused_wound`. Matches.
- Treatment attempt: `TreatmentAttempt.target_wound` and `health_mended`, with a unique constraint on the helper and the wound. Matches.

Verdict: matches.

## Visual checklist

| Element | Expected | Result | Evidence |
|---|---|---|---|
| S1 heading and placement | A wound list opens in the turn panel under the target once the ally is picked | MATCH | screen1-wound-list-opened.png |
| S1 technique and target controls | The healing technique and the ally are chosen before the list opens | MATCH | screen1-wound-list-opened.png; the host's chips stand in for the demo's two selects, unchanged by this PR |
| S1 "Wound to mend" label | The list is headed "Wound to mend" | MATCH | screen1-wound-list-opened.png shows "WOUND TO MEND" |
| S1 row order and names | Major wounds first, then round 1 injuries, then round 3 injuries, named as in the demo | MATCH | screen1-wound-list-opened.png |
| S1 sub-line | "Round N · Size N" (approved deviation from the demo's wording), on one line | DIVERGES | F2: wraps with a dangling dot in the rail |
| S1 amount | A bold number at the right over the words "can still heal" | DIVERGES | F2: one inline line "Can still heal 33" in normal weight |
| S1 amounts | 33, 30, 14 and "Heals next round" | MATCH | screen1-wound-list-opened.png |
| S1 healable bars, open rows | Bar width equals what can still be healed over the size | MATCH | screen1-wound-list-opened.png: 73, 73 and 67 percent |
| S1 healable bar, waiting row | The dimmed row's bar is empty | DIVERGES | F1: about 75 percent full |
| S1 picked row | Teal border and a filled dot at the left | DIVERGES | F3: teal border and ring, no dot |
| S1 default pick | The row a bare heal mends is shown picked (approved deviation: most left, not the first row) | MATCH | screen1-wound-list-opened.png, row 1 ringed |
| S1 pick moves | Choosing another row moves the mark | MATCH | screen1-wound-round-1-picked.png |
| S1 pick kept | After a reload the round 1 row is still picked | MATCH | screen1-wound-round-1-kept-after-reload.png |
| S1 waiting row | Dimmed, "Heals next round", cannot be picked | MATCH | screen1-wound-list-opened.png dimmed; spec asserts the button is disabled. The row is partly cut off and under the combat button (N2) |
| S1 fading tier | Amber for a wound about to go stale | MATCH | Approved deviation: no amber tier; all open rows are teal |
| S1 hidden condition | No condition name anywhere in the list | MATCH | spec asserts the seeded name "Field wound" is absent; none visible in screenshots |
| S1 in-card hint | "A better roll mends more... one try at each wound." | DIVERGES | F4: not rendered anywhere |
| S1 caption under the stage | The 75 percent and 5 point explanation | MATCH | Approved deviation: left out under the no-overexplaining-copy rule |
| S1 Declare button | A button that declares the heal | MATCH | The host's "Submit declarations" (heal-declared.png shows it greyed after submit); not changed by this PR |
| S1 theme | The demo's dark game stage | MATCH | Build uses theme tokens with dark variants (N1); the dark theme was not shot |
| S2 entry point | A scene player reaches the treat list from a person | MATCH | screen2-persona-menu-treat.png shows "Treat..." on Brannoch Vale |
| S2 header row | "Treat [target] with [treatment]" selects | DIVERGES | F5: the dialog is titled "Offer treatment to Brannoch Vale" and repeats the treatment name per row |
| S2 rows | Three rows, one per wound a mending treatment can reach; the round 3 wound is not offered | MATCH | screen2-treat-dialog-wounds.png |
| S2 row figures | Name, "Round N · Size N", amount and bar, as in the fight picker | MATCH | screen2-treat-dialog-wounds.png: 33, 30, 14 and bars at 73, 73 and 67 percent |
| S2 picked row and dot | A radio dot and a ringed picked row | DIVERGES | F3 and F5: no pick state |
| S2 submit | One "Offer treatment" button under the list | DIVERGES | F5: an "Offer" button on each row |
| S2 hidden condition | No condition name | MATCH | screen2-treat-dialog-wounds.png |
| S3 listing | The `wounds` command prints a numbered list with size and amount, ending "heals next round" for the filling wound | MATCH | journey `test_the_wounds_command_lists_each_wound_by_the_number_a_cast_takes` |
| S3 listing header and line shape | "Guard's wounds (round 3)" and aligned columns | DIVERGES | N4: "Wounds on Garrick:" with parenthesised tails |
| S3 cast naming a wound | A cast that ends in `wound=3` mends the third listed wound | MATCH | journey `test_a_cast_naming_a_wound_number_mends_that_wound` |
| S3 cast naming none | Mends the wound with the most left | MATCH | journey `test_a_cast_naming_no_wound_mends_the_one_with_the_most_left` |
| S4 minor wound row | One per character, fight and round; size grows with each later hit | MATCH | `unique_minor_wound_per_sheet_fight_round`; `record_minor_damage` |
| S4 major wound row | One per hit at the threshold; condition only when the check failed | MATCH | `Wound.condition_instance` nullable; journey for a passed check |
| S4 declared heal row | Holds the chosen wound | MATCH | `CombatRoundAction.focused_wound` |
| S4 treatment attempt row | Holds the wound tried and the amount mended; one per healer per wound | MATCH | `TreatmentAttempt.target_wound`, `health_mended`, `unique_treatment_attempt_per_helper_target_wound` |

## Requirement ledger

| ID | Status | Evidence | Authorized decision |
|---|---|---|---|
| S1-content | PASS | The four rows, names, sizes and amounts equal the demo's (screen1-wound-list-opened.png) | |
| S1-layout | FAIL | F2: sub-line wraps in the rail; amount is inline, not stacked | |
| S1-bars | FAIL | F1: the waiting row's bar shows 75 percent against an empty bar in the demo | |
| S1-selection | FAIL | F3: the dot is not built; border and ring only | |
| S1-copy | FAIL | F4: the in-card hint is not rendered and no ruling covers it | |
| S1-behavior | PASS | Picking, keeping after reload and the default pick are shown in three screenshots | |
| S2-content | PASS | Three rows with figures equal to the demo (screen2-treat-dialog-wounds.png) | |
| S2-interaction | FAIL | F5: per-row Offer buttons against the demo's pick then one button | |
| S3-telnet | PASS | Four journeys type the listing, a named cast and a bare cast through the handler | |
| S4-rows | PASS | Models and constraints read; the four rows exist as the demo describes | |
| Theme | BLOCKED | Only the light theme was rendered; the demo's palette is dark | |

## Unresolved findings

- F1 (defect): the waiting row's bar is about 75 percent full; the demo draws it empty. Show 0 when `heals_next_round` is true (`frontend/src/vitals/woundLabels.ts`, `woundHealablePercent`).
- F2 (defect): in the rail the amount is inline and the name and sub-line wrap, leaving "Round 2 ·" at a line end. Stack the amount as the demo does (`frontend/src/vitals/components/WoundFigures.tsx`).
- F3 (scope question): the demo's radio dot is not built.
- F4 (scope question): the in-card hint "A better roll mends more... one try at each wound." is not rendered, and no ruling says whether it falls under the copy rule or under "bare limits".
- F5 (scope question): the treat dialog repeats the treatment on each row with its own Offer button; the demo shows a pick and one Offer treatment button.
- N4 (note for the maintainer): the telnet header and line shape are not the demo's wording.
- Evidence gaps: the dark theme was not shot; `screen1-heal-declared.png` does not show the ready badge or a locked list; the fourth row is cut off and covered by the combat button in the Screen 1 pictures. A re-shoot with the rail scrolled to show the whole list and the Submit button, and one in the dark theme, would close these.


## Screenshot storage

The six screenshots sit beside this report on the reviewer's disk but are not committed: the `image-path` pre-commit hook refuses images under `docs/pr-evidence/`, and the repo's evidence rules keep images off the branch. Before the PR opens they are posted with `just shot-post`, the Markdown links above are replaced by the URLs it prints, and this report is posted as a PR comment (`PR_EVIDENCE_URL`). Until then the image paths above are the file names of the screenshots from run 20261207T174803Z.

## Proposed mechanical check

A component test beside `frontend/src/vitals/__tests__/woundLabels.test.ts` that renders `WoundFigures` for a wound with `heals_next_round: true` and a non-zero `healable_left` and asserts the bar's width style is 0. This catches F1 for good. The `woundHealablePercent` unit test would cover the same case at the function level.
