# The next five pieces of work, 27 December

Read `tmp/finish.md` on the branch `claude/audit-brief` first: `git fetch origin claude/audit-brief`, then `git show origin/claude/audit-brief:tmp/finish.md`. Everything in it holds here, with these changes:

- All paused branches it speaks of that belong to #5675, #5676, #5681, #5682 and #5698 are in `main` now. Start from `origin/main`.
- Drafts that belong together stack: each one's base is the branch below it. The lowest has the base `main`.
- When GitHub's tests are done, read what is red and repair it, if your session is still running. Never end your turn to wait.
- A code review often arrives after you are gone. Write the pull request so that somebody else can go on from it.
- Run `tools/agents/lean-diff-reviewer.md` on your diff with a fresh subagent, as the root `CLAUDE.md` says, and act on its verdict.

Your message names ONE of the parts below.

## styles

The magic and the fighting styles that came in tonight with #5964, played by people. Nobody has cast the new techniques in a browser yet, and the first players arrive this weekend.

1. Read `tmp/play.md` on the same branch for how to set up, how to play, what a finding is, how to repair, and how to report. In place of its branch use `origin/main`. Its pull request rules hold, with the base `main`, the branch `claude/play-styles`, and at most 12 files.
2. As a superuser, press every group on `/admin/_default_rows/`. Make what a game needs beside that in the admin (an area, a room, a Beginning that can be finished), as staff would.
3. Make five characters through the web pages, one for each starting Path. Give each another Gift, another fighting style, and one of the three techniques (offense, defense, utility), so that all three kinds and at least two styles of each kind of defense are played. Staff approve them.
4. In one room and one scene: each character casts what they have, on themselves, on an ally, on a stranger, and on nobody. Read what everybody in the room reads. Then a fight with a game master and two opponents: every technique again, a Strike with the right weapon and with a wrong one, armor that the style does not list, a covenant vow that the style lists and one that it does not. Then the same fight as a duel of two players. One of the five plays on telnet.
5. For every technique kind on every Path (fifteen in all) say in the report: cast, not castable, or cast with no effect that anybody could notice.

Stop after about two hours.

## words

Small faults of wording that players see. One pull request, at most 25 files, no migration. Title: "Bug fix: players no longer read code words". Branch `claude/no-code-words`.

1. The breakdown of a technique's power names its parts after functions in the code, for example "vow situational power". `_power_term_label` in `src/world/magic/services/techniques.py` builds them. Give every power term a written name, and let the vow's term name the vow that is engaged. Find every place that shows these lines and look at them.
2. The list below holds places on player pages where a value from the server may be shown as it is stored, such as `major_favor`. For each: find out what the server sends and what the player reads. Many are right already, because the server sends a name. Where a player reads a code word, use the name the server already sends (`*_display`) or the helper that already does this. Leave staff pages and staff builders alone. Say in the body, in one line for each group, what was already right.
   `actions/ActionDeclarationCard.tsx:534`, `almanach/front/FrontPage.tsx:168`, `almanach/person/PersonPage.tsx:260`, `almanach/title/HoldingRow.tsx:63`, `almanach/title/TitlePage.tsx:206,237,351,460,651,799`, `battles/components/PlaceDetailPanel.tsx:156,193`, `battles/components/PlaceNode.tsx:83`, `battles/pages/BattleWriteupPage.tsx:87,171`, `boundaries/components/TreasuredSubjectList.tsx:76`, `buildings/components/ComfortSection.tsx:73`, `buildings/components/DecorationDialog.tsx:76`, `character_sheets/components/sheet/SheetPanel.tsx:285`, `character_sheets/components/sheet/panels.tsx:108,236`, `combat/modals/DeepLinkModalHost.tsx:119,136`, `combat/standoff/StandoffSummaryCard.tsx:38`, `events/components/EventInvitations.tsx:191`, `home/hall/WorldBand.tsx:73`, `journals/components/JournalRow.tsx:203`, `magic/components/threads/AcceptOfferDialog.tsx:53`, `magic/components/threads/TeachingOfferCard.tsx:40`, `magic/components/threads/ThreadCard.tsx:51`, `magic/pages/ThreadDetailPage.tsx:202`, `missions/pages/JournalPage.tsx:98,136`, `org_books/pages/OrgBooksPage.tsx:214,340,379`, `orgs/pages/DossierPage.tsx:104`, `orgs/pages/OrgPage.tsx:301,342`, `reclamation/pages/ReclamationPage.tsx:47`, `reputation/components/ReputationTab.tsx:206`, `sheet_update_requests/components/UpdatesTab.tsx:163`, `social/pages/BlocksSettingsPage.tsx:29`, `spread/SpreadTaleDialog.tsx:118`, `status/components/StatusPanel.tsx:170`, `stories/components/StoryLog.tsx:102`, `submissions/pages/PetitionPage.tsx:213`, `tables/components/TableHooks.tsx:125`, `tables/components/TableStoryRoster.tsx:92`, `tasking/components/OperationsSection.tsx:29` (all under `frontend/src/`; the line numbers are a day old).
3. When the connection drops, a player may read the browser's own words "Failed to fetch". Find the one place where an error of the network becomes a sentence, and say there in plain words that the game could not be reached and that they can try again. If there is no such place, leave this out and say so.
4. The new names and sentences go through `tools/agents/plain-prose-reviewer.md` with a fresh subagent.

## tables

#5680, its second step: the level tables are in every test database since #5688, so the calls that fill them again go. Read "#5680" in `tmp/issue-audit/report-one.md` on `claude/issue-audit-one`. The counts in it are a day old. Branches `claude/5680-<area>`, each at most 50 files, stacked, in this order: combat, the other game packages, the journeys. Title: "Test cleanup: <area> tests no longer fill the level tables again".

- Remove the calls and nothing else. No test is rewritten, renamed or moved, and no expected value changes. A test that fails without its call relied on something else that the call did, for example a cleared cache. Find out what, and say it in the body.
- `just test-fast` passes on SQLite for every module you changed, with the same number of tests before and after. The journeys carry a Postgres tag: run them on Postgres.
- `seed_damage_levels()` goes in the last part, when nothing uses it.

## docs

#5684, the rest of it: missions, battles, areas, and every shorter section of `docs/systems/INDEX.md` that still repeats what a system's own document says. Read #5684, then `docs/systems/magic.md` and the pull requests #5954 to #5957 for how the earlier parts did it. Documents only. Branches `claude/5684-part-seven` and up, each at most 50 files and 10,000 lines, stacked. The one sentence in the root `CLAUDE.md` is the last commit of the last part and stands alone.

- Every statement is checked against the code of `origin/main` before it is kept. A false one is dropped and listed.
- A second fresh subagent compares the old section with the new text and looks for a fact that was lost.
- No link breaks: check every link and every heading that another file points at.

## harm

#5691: one function for every way a character is hurt. This code decides who dies. Read #5691 and "#5691" in `tmp/issue-audit/report-one.md` on `claude/issue-audit-one`. The branch `origin/refactor-5691-cleanup-one-function-for-every-way-a-cha` holds the first of two steps. Continue it on a new branch `claude/5691-harm`.

- Read `harm/injuries.py` line by line against today's `process_damage_consequences` and everything #5664, #5676 and #5964 changed in `src/world/vitals/`. Write the comparison into the body: what each old branch did and where it is now.
- No player may notice anything. The journeys that exist pass with nothing they expect changed. A test that needs another expected value means that the change is wrong.
- Each pull request has at most 50 files. Move the callers in two or three stacked parts. The old functions stay as thin calls of the new one until the last part removes them.
- Only the first step. The second one (poison, traps, vehicles) waits for the maintainer.
- Two fresh reviewers at the end, each told only to find a way in which somebody now lives, dies, or is wounded who would not have been before. One of them reads the whole of `src/world/vitals/harm/`.

## Report

Your last message, under 1,100 characters: each pull request with its head commit and size, what you decided, what you left out and why, and any fault you saw in other code.
