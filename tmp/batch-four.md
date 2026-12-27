# The next pieces of work, 27 December, afternoon

Read `tmp/finish.md` on the branch `claude/audit-brief` first: `git fetch origin claude/audit-brief`, then `git show origin/claude/audit-brief:tmp/finish.md`. Everything in it holds here, with these changes:

- There is no paused branch. Run `git fetch origin main` and start from the fetched `origin/main`.
- Each pull request has the base `main` and at most 15 files. No migration.
- Faults of the game are repaired, not filed. Where your message has no issue number, the body gets the line `No issue: <reason>`.
- A regression test is written first, seen failing on the old code, and has `@tag("regression")` and a docstring that begins `Regression for #<your pull request's number>.` Fill the number in once you know it. Paste the failure and the pass into the body.
- A fix for a fault that is in `main` also extends the reviewer agent in `tools/agents/` whose class it belongs to, by a few lines. See `tools/agents/README.md`.
- Run `tools/agents/lean-diff-reviewer.md` on your diff with a fresh subagent, as the root `CLAUDE.md` says, and act on its verdict.
- When GitHub's tests are done, read what is red and repair it, if your session is still running. Never end your turn to wait. A code review often arrives after you are gone, so write the pull request for somebody who goes on from it.

Your message names ONE of the parts below.

## rooms

Two small pull requests about features of rooms and tasks of organizations.

**First: a room can get a new feature after the old one is gone.** Branch `claude/new-room-feature`. Title: "Bug fix: a room can get a new feature after its old one is removed".

1. `RoomFeatureInstance` is one row for each room, and removing a feature only sets `dissolved_at`. The checks before an install (`StartRoomFeatureProjectAction` in `src/actions/definitions/room_features.py` and `staff_install_feature` in `src/world/room_features/services.py`) look at active features only, so they accept the room. At the end `_install_or_level_feature` creates a second row for the same room, and the database refuses it. Players have paid into the project by then. Check this by playing it: install, remove as staff, install again, once with the same kind and once with another kind.
2. Three other places create the row: `src/world/items/crafting/station.py`, `src/world/magic/services/sanctum_install.py`, and `src/world/worship/consecration_services.py`. `found_shrine` in the last one says why a dissolved row of another kind keeps the room's slot today: a dissolved Sanctum is history that the story needs. That reason holds for kinds that have a details row with a story, and it does not hold for a notice board or a social hub. Write ONE function in `src/world/room_features/services.py` that puts a feature into a room, and let all four places use it. A kind without a story gives the slot back. A dissolved Sanctum keeps its row and its details, so a project in that room refuses at the start. It refuses in a plain sentence and before anybody pays. The body lists every kind and says which of the two it is.
3. Two rules that staff can set on a kind of feature are not read when a project starts: `allowed_building_kinds` and `required_building_owner_types`. A function near line 383 of `sanctum_install.py` reads the second one for a Sanctum. Read both in the same place for a player's install, an upgrade excepted. No rows means no limit. A room that stands in no building fails a limit on building kinds. The refusal is a plain sentence that names what is allowed. Staff who install by hand are not limited.
4. A journey through `JourneyCase` shows it: a player starts a project in a room whose old feature is gone, others pay, and the feature stands.

**Second: the rule on a task is read.** Branch `claude/task-rule`. Title: "Bug fix: the rule on an organization's task is now applied".

1. `TaskTemplate.eligibility_rule` (`src/world/tasking/models.py`) says who may issue and who may take a task. Staff can fill it in, and nothing reads it. `NPCServiceOffer.eligibility_rule` is the pattern: see `docs/systems/predicates.md`.
2. In `src/world/tasking/services.py`, `create_task` reads it for the persona who issues the task, and `accept_task` and `assign_agent` read it for the persona who takes it. An empty rule stops nobody. Add one typed error with a plain `user_message`, and let the views and commands answer with it the way they answer with the errors that are there.
3. The page offers a member the templates to issue. If a template that the member may not issue is easy to leave out of that list with one evaluation for each template, do so. If not, leave the list alone and say so.
4. Journeys, not unit tests. The help text and `docs/systems/tasking.md` say the same as the code.

## commands

Documents only, one pull request, at most 25 files. Branch `claude/command-reference`. Title: "Documentation cleanup: the command reference names only commands that exist".

1. `src/commands/REFERENCE.md` names commands that do not exist. Compare every command, switch, and alias in it with the command classes in `src/commands/` and the command sets that players and staff get. Correct a wrong one, drop one that is gone, and add one that players have and that is missing. A small script that reads the command sets is a good way to compare. Paste its output into the body and do not commit it.
2. Folder guides (`CLAUDE.md` beside the code) under `src/world/locations/` and `src/world/weather/`, and `src/world/missions/AGENT_GLOSSARY.md`, hold lines that are no longer true. The glossary still gives an old lowest number for Legend. Check every statement in these three against the code, and correct or drop the false ones.
3. Find Markdown links in `docs/`, `src/`, `tools/`, and the root that lead to no file or to no heading, and mend them. Leave out every file that the open pull requests #5973 and #5975 change (`gh api repos/Arx-Game/arxii/pulls/<N>/files --paginate --jq '.[].filename'`).
4. `docs/testing/journey-inventory.md` is generated. Generate it again as the last commit, with the command that its first lines name.
5. A second fresh subagent takes twenty corrected statements at random and checks each one against the code.

## Report

Your last message, under 1,100 characters: each pull request with its head commit and size, what you decided, what you left out and why, and any fault you saw in other code.
