# Review evidence

- Reviewed revision: `36c0c5013f54deec2489ef034cf9114ab0cbec89`
- Reviewer: `demo-fidelity-reviewer` (local agent pass, second round: vision comparison of committed-path screenshots against the demo source, after the fixes in 69c060627, 97a4e288d and 36c0c5013)
- Reviewer verdict: PASS
- Application/build identity: the worktree for #5436 at the revision above, run by `just shot --spec e2e/evidence/fight-healing-5436.spec.ts` (screenshot run stamp 20261207T182206Z, 2 passed), a live Django server and the real Vite bundle, database `rt_5436` seeded by `integration_tests.live_seeds.seed_fight_healing_spec()`
- Environment: devcontainer (Linux, WSL2), Chromium driven by Playwright, no mocked `/api/**`; the reviewer started no server and no browser and read the pictures the coordinator's run produced
- Viewports/themes: Screen 1 at 1500 x 1300 and Screen 2 at 1440 x 1000, both in the light theme. The dark theme was not rendered (evidence gap, see Unresolved findings); the code carries dark variants for every colour it sets. The demo draws its stages on the game's dark palette
- Approved design: https://claude.ai/artifact/R8qKHXv5eu2fXLvQKXAHRH (issue #5436 spec block, "Demo"); compared through its HTML source `/tmp/claude-1000/s/863633510820/scratchpad/5436-demo.html`, which the coordinator names as the source of that artifact. The hosted artifact was not re-fetched in this pass
- Visual review: completed for Screens 1 and 2 by comparing the six screenshots with the demo's markup, styles and sample data. Screen 3 (telnet) and Screen 4 (rows) were compared against code and journeys, because they have no pixels
- Visual verdict: PASS
- Screenshots: ![Screen 1, the wound list opened under the target](docs/pr-evidence/5436-fight-healing-demo-fidelity/screen1-wound-list-opened.png) ![Screen 1, the round 1 injuries row picked](docs/pr-evidence/5436-fight-healing-demo-fidelity/screen1-wound-round-1-picked.png) ![Screen 1, after Submit declarations](docs/pr-evidence/5436-fight-healing-demo-fidelity/screen1-heal-declared.png) ![Screen 1, the pick kept after a reload](docs/pr-evidence/5436-fight-healing-demo-fidelity/screen1-wound-round-1-kept-after-reload.png) ![Screen 2, the persona menu offering Treat](docs/pr-evidence/5436-fight-healing-demo-fidelity/screen2-persona-menu-treat.png) ![Screen 2, the Treat dialog with one row per wound](docs/pr-evidence/5436-fight-healing-demo-fidelity/screen2-treat-dialog-wounds.png)
- Comparison notes: see "Screen by screen" below. The five findings of round one are closed: four by code (F1, F2, F3, F5) and one by owner ruling (F4), and the telnet wording note by owner ruling. Remaining differences are narrow-rail adaptations and the unshot dark theme
- Tested interactions: the spec `frontend/e2e/evidence/fight-healing-5436.spec.ts` picks the healing technique and then the ally and reads the wound list (four rows, the fourth disabled); checks that the row a bare heal mends is shown as picked; picks the round 1 injuries row; clicks Submit declarations and waits for the ready badge; reloads and checks that picking the technique and ally again shows the round 1 row still picked; signed in as a scene participant it opens the persona menu, chooses Treat and reads the dialog (header, three rows, one Offer treatment button). The reviewer did not repeat any interaction
- Fixture/live boundary: live server, live API and the real React bundle. Fixture: the fight, the four wounds (45, 41, 21 and 8 damage) and the two logins are seeded rows; the round is never resolved, so no heal's amount was observed in a browser (the journeys cover resolution), and the Offer treatment button was not clicked. Telnet and the rows the fight writes were read from code and `src/integration_tests/test_fight_wounds_journeys.py`, not run
- Overall outcome: PASS

## Approved-design reference

The demo is the page the issue #5436 spec names as approved. Where it disagrees with the build, the demo wins unless a ruling overrides it. Rulings applied and not reported as findings: the default pick is the wound with the most left to heal (not the first row); no amber "fading" tier; the sub-line reads "Round N · Size N"; the caption under Screen 1 is left out under the no-overexplaining-copy rule; the picker label reads "Wound to mend"; the owner ruled that the in-card line "A better roll mends more... one try at each wound." stays out; and the owner approved the telnet wording "Wounds on {name}:" with "None." for an empty list. The spec's decision 3 (placeholder wording) and its rule that a wound never shows its condition's name also apply.

## Round one findings and how they stand

| Finding | Round one | Now, at 36c0c5013 |
|---|---|---|
| F1 the filling wound's bar was 75 percent full | defect | Closed. `woundHealablePercent` returns 0 for a wound that heals next round (`frontend/src/vitals/woundLabels.ts`), with a regression test; the fourth row's bar is empty in `screen1-wound-list-opened.png` |
| F2 amount inline, name and sub-line wrapped | defect | Closed. A bold number sits over a small "can still heal" label at the right, and "Round 2 · Size 45" stays on one line in the rail |
| F3 no radio dot | scope question | Closed. Each row has a radio dot, filled on the picked row, in both the fight list and the treat dialog |
| F4 in-card hint not rendered | scope question | Closed by owner ruling: the line stays out |
| F5 per-row Offer buttons in the treat dialog | scope question | Closed. The dialog has a "Treat Brannoch Vale with Field Mend Treatment" header, a pick list and one "Offer treatment" button |
| N4 telnet wording | note | Closed by owner approval |
| Heal-declared picture showed no ready state | evidence gap | Closed. `screen1-heal-declared.png` shows "Ready: waiting for round to advance" and the list locked with the round 1 row picked |

## Screen by screen

### Screen 1: the turn panel, a heal aimed at an ally opens the ally's wounds

What the demo shows: under the target, "Wound to mend" and four rows. Each row has a radio dot, a name, a sub-line, a bold number over "can still heal" at the right, and a bar of the part still healable. The picked row has a teal border and a filled dot. The last row is dimmed, reads "Heals next round" and its bar is empty.

What the build renders at 36c0c5013 (`screen1-wound-list-opened.png`): in the "Your Turn: Round 3" panel the list opens under the ally chips, headed "WOUND TO MEND". Rows: "Major wound / Round 2 · Size 45 / 33 can still heal", "Major wound / Round 2 · Size 41 / 30 can still heal", "Round 1 injuries / Round 1 · Size 21 / 14 can still heal" and "Round 3 injuries / Round 3 · Size 8 / Heals next round" dimmed with an empty bar. The first row is ringed with a filled dot (the wound a bare heal mends). Picking the round 1 row moves the ring and the filled dot (`screen1-wound-round-1-picked.png`). After Submit declarations the panel shows "Ready: waiting for round to advance", the controls greyed and the round 1 row still picked (`screen1-heal-declared.png`). After a reload, choosing the technique and the ally again shows the round 1 row picked (`screen1-wound-round-1-kept-after-reload.png`). No condition name appears.

Remaining differences, none a defect:

- N1. In the narrow rail the label "can still heal" wraps to two lines ("can still / heal") and "Round 1 injuries" and "Round 3 injuries" wrap to two lines. The demo is drawn about four times wider. The wrap was chosen in 36c0c5013 so the size line keeps its room, and no word is cut or left dangling.
- N2. The picker uses the theme's card tokens, so rows are white in the light theme where the demo stage is dark. `frontend/CLAUDE.md` requires theme tokens with `dark:` variants, so this is correct. In `WoundFigures.tsx` and `WoundPicker.tsx` every set colour has a dark variant (teal 600 over 400, teal 700 over 300, the ring and the radio dot), and the unpicked dot, the bar track and the card use tokens. No dark variant is missing.
- N3. In `screen1-heal-declared.png` the third row is cut off by the bottom of the window and the round combat button. The row is fully visible in the other three pictures.
- The demo's "Declare" button is the host card's "Submit declarations" button, unchanged by this PR; the ready state it produces is shown.

Verdict: matches.

### Screen 2: scene treat panel, one row per wound a mending treatment can reach

What the demo shows: a header "Treat [target] with [treatment]", a wound list with a radio dot on the picked row, three rows (the round 3 wound is not offered), and one "Offer treatment" button.

What the build renders (`screen2-persona-menu-treat.png`, `screen2-treat-dialog-wounds.png`): the persona menu on Brannoch Vale offers "Treat...". The dialog "Offer treatment to Brannoch Vale" has the header "Treat Brannoch Vale with Field Mend Treatment", three rows with radio dots (33, 30 and 14 over "can still heal", bars at 73, 73 and 67 percent). The spec first asserts that the row with the most left is picked and then clicks the round 1 row, so the picture shows the pick moved to that row (N5). One "Offer treatment" button sits under the list. No condition name and no round 3 row.

Remaining differences, none a defect:

- N4. The demo draws the treatment as a select in the header row; the build writes it in the header sentence. The treatment is one per group, as in the demo.
- N5. The picked row in `screen2-treat-dialog-wounds.png` is the round 1 injuries row, not the 33 row. The spec asserts the 33 row is picked first (the code's default) and then clicks the round 1 row before the shot, so the picture shows a pick that moved. The default itself is asserted in the spec, not pictured.
- N6. The dim overlay stops partway down the page. This is a full-page capture artifact.
- The Offer treatment button was not clicked in this run, so the request it sends is covered by the component test `TreatActionPanel.test.tsx`, not by a picture.

Verdict: matches.

### Screen 3: telnet, a numbered listing and a heal that names one

Read from `src/commands/conditions.py` (`CmdWounds`), `src/commands/combat.py` (`_extract_wound_keyword`) and the typed journeys in `src/integration_tests/test_fight_wounds_journeys.py`. `wounds Garrick` lists "Wounds on Garrick:" then four numbered lines with round, size and what can still be healed, ending "heals next round" for the filling wound, and "None." for an empty list. A cast ending in `wound=3` mends the third listed wound; a cast with no wound mends the one with the most left; bad numbers are refused and declare nothing. The header wording is the owner-approved one. This screen was verified from journeys that type the commands, not from a run by the reviewer.

Verdict: matches.

### Screen 4: what the fight writes

Read from `src/world/vitals/models.py`, `src/world/vitals/wounds.py`, `src/world/combat/models.py`, `src/world/conditions/models.py` and migrations 0148 to 0150. No rows were inspected in a database.

- Wound, kind Minor: one row per character, fight and round (`unique_minor_wound_per_sheet_fight_round`), size grows with each later hit.
- Wound, kind Major: one row per hit at the threshold, with a nullable `condition_instance` empty when the wound check passed.
- Declared heal: `CombatRoundAction.focused_wound`.
- Treatment attempt: `TreatmentAttempt.target_wound` and `health_mended`, one per healer per wound.

Verdict: matches.

## Visual checklist

| Element | Expected | Result | Evidence |
|---|---|---|---|
| S1 placement | A wound list opens in the turn panel under the target once the ally is picked | MATCH | screen1-wound-list-opened.png |
| S1 technique and target controls | The healing technique and the ally are chosen before the list opens | MATCH | screen1-wound-list-opened.png; the host's chips stand in for the demo's two selects, unchanged by this PR |
| S1 "Wound to mend" label | The list is headed "Wound to mend" | MATCH | screen1-wound-list-opened.png shows "WOUND TO MEND" |
| S1 row order and names | Major wounds first, then round 1 injuries, then round 3 injuries | MATCH | screen1-wound-list-opened.png |
| S1 radio dot | A dot at the left of each row, filled on the picked row | MATCH | screen1-wound-list-opened.png and screen1-wound-round-1-picked.png |
| S1 sub-line | "Round N · Size N" (approved wording) on one line | MATCH | screen1-wound-list-opened.png: "Round 2 · Size 45" on one line |
| S1 amount | A bold number at the right over "can still heal" | MATCH | screen1-wound-list-opened.png: 33, 30 and 14 in bold teal, label under each (wraps to two lines, N1) |
| S1 healable bars, open rows | Bar width equals what can still be healed over the size | MATCH | screen1-wound-list-opened.png: 73, 73 and 67 percent |
| S1 healable bar, waiting row | The dimmed row's bar is empty | MATCH | screen1-wound-list-opened.png: no teal on the fourth row's bar |
| S1 picked row | Teal border and a filled dot | MATCH | screen1-wound-round-1-picked.png |
| S1 default pick | The row a bare heal mends is shown picked (approved: most left, not the first row) | MATCH | screen1-wound-list-opened.png, row 1 ringed and filled |
| S1 pick moves | Choosing another row moves the mark | MATCH | screen1-wound-round-1-picked.png |
| S1 pick kept | After a reload the round 1 row is still picked | MATCH | screen1-wound-round-1-kept-after-reload.png |
| S1 waiting row | Dimmed, "Heals next round", cannot be picked | MATCH | screen1-wound-list-opened.png dimmed, radio grey; the spec asserts the button is disabled |
| S1 colour roles | Teal for what a heal can mend, grey for the waiting row | MATCH | screen1-wound-list-opened.png in the light theme |
| S1 fading tier | Amber for a wound about to go stale | MATCH | Approved deviation: no amber tier; every open row is teal |
| S1 hidden condition | No condition name anywhere in the list | MATCH | the spec asserts the seeded name "Field wound" is absent; none visible in any screenshot |
| S1 in-card hint | "A better roll mends more... one try at each wound." | MATCH | Owner ruling: the line stays out; it is not rendered |
| S1 caption under the stage | The 75 percent and 5 point explanation | MATCH | Approved deviation: left out under the no-overexplaining-copy rule |
| S1 Declare button | A button that declares the heal | MATCH | The host's "Submit declarations"; screen1-heal-declared.png shows the ready state after it |
| S2 entry point | A scene player reaches the treat list from a person | MATCH | screen2-persona-menu-treat.png shows "Treat..." on Brannoch Vale |
| S2 header | "Treat [target] with [treatment]" | MATCH | screen2-treat-dialog-wounds.png: "Treat Brannoch Vale with Field Mend Treatment" |
| S2 rows | Three rows, one per wound a mending treatment can reach; the round 3 wound is not offered | MATCH | screen2-treat-dialog-wounds.png |
| S2 row figures | Name, "Round N · Size N", bold amount over "can still heal", bar, as in the fight picker | MATCH | screen2-treat-dialog-wounds.png: 33, 30, 14 and bars at 73, 73 and 67 percent |
| S2 radio dot and pick | A radio dot and a ringed picked row | MATCH | screen2-treat-dialog-wounds.png: three dots, the picked row ringed and filled |
| S2 submit | One "Offer treatment" button under the list | MATCH | screen2-treat-dialog-wounds.png |
| S2 hidden condition | No condition name | MATCH | screen2-treat-dialog-wounds.png |
| S3 listing | The `wounds` command prints a numbered list with size and amount, ending "heals next round" for the filling wound | MATCH | journey `test_the_wounds_command_lists_each_wound_by_the_number_a_cast_takes` |
| S3 listing header | "Wounds on {name}:" (owner-approved wording) and "None." for an empty list | MATCH | journeys for the listing and for a character with no wound |
| S3 cast naming a wound | A cast that ends in `wound=3` mends the third listed wound | MATCH | journey `test_a_cast_naming_a_wound_number_mends_that_wound` |
| S3 cast naming none | Mends the wound with the most left | MATCH | journey `test_a_cast_naming_no_wound_mends_the_one_with_the_most_left` |
| S4 minor wound row | One per character, fight and round; size grows with each later hit | MATCH | `unique_minor_wound_per_sheet_fight_round`; `record_minor_damage` |
| S4 major wound row | One per hit at the threshold; condition only when the check failed | MATCH | `Wound.condition_instance` nullable; journey for a passed check |
| S4 declared heal row | Holds the chosen wound | MATCH | `CombatRoundAction.focused_wound` |
| S4 treatment attempt row | Holds the wound tried and the amount mended; one per healer per wound | MATCH | `TreatmentAttempt.target_wound`, `health_mended`, `unique_treatment_attempt_per_helper_target_wound` |

## Requirement ledger

| ID | Status | Evidence | Authorized decision |
|---|---|---|---|
| S1-content | PASS | Four rows, names, sizes and amounts equal the demo's (screen1-wound-list-opened.png) | |
| S1-layout | PASS | Radio dot, name over sub-line, bold amount over label; sub-line on one line | |
| S1-bars | PASS | Open rows at 73, 73 and 67 percent; the waiting row empty; regression test in woundLabels.test.ts | |
| S1-behavior | PASS | Default pick, pick change, declared ready state and pick kept after reload shown in four screenshots | |
| S1-copy | PASS | Hint line absent by owner ruling; caption absent by approved deviation | |
| S2-content | PASS | Header, three rows with figures equal to the demo, one Offer treatment button (screen2-treat-dialog-wounds.png) | |
| S3-telnet | PASS | Typed journeys cover the listing, a named cast, a bare cast and refusals; wording owner-approved | |
| S4-rows | PASS | Models and constraints read; the four rows exist as the demo describes | |
| Dark-theme | OUT_OF_SCOPE | Only the light theme was shot; the code has a dark variant for every colour it sets | Coordinator, in the re-review request of this pass: recorded as an evidence gap, not a failure, since no dark variant is missing |

## Unresolved findings

- None

## Evidence gaps (not findings)

- The dark theme was not rendered. The demo draws its stages on a dark palette and the build uses theme tokens with `dark:` variants, so the teal on a dark card, the radio dot and the empty bar track in the dark theme have not been seen. A shot with the dark theme on would close this.
- The Offer treatment button was not clicked in the browser run, and no round was resolved, so the amount a heal mends is not seen on a screen. The component test and the journeys cover both.
- The hosted demo artifact was not re-fetched; its HTML source was used.

## Screenshot storage

The six screenshots (from run 20261207T182206Z) sit beside this report on the reviewer's disk but are not committed: the `image-path` pre-commit hook refuses images under `docs/pr-evidence/`, and the repo's evidence rules keep images off the branch. Before the PR opens they are posted with `just shot-post`, the Markdown links above are replaced by the URLs it prints, and this report is posted as a PR comment (`PR_EVIDENCE_URL`).

## Proposed mechanical check

The check proposed in round one is in place: `woundLabels.test.ts` asserts a wound still filling draws an empty bar. A component test that renders `WoundFigures` with `picked` true and false and asserts the radio dot's fill would guard F3 the same way.
