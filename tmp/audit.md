# Audit before the deploy

The live game runs commit `dfb1e91b7`. Everything on `main` after it goes live in one deploy. This audit looks for defects and dangers in it first. Each session takes one area from the list at the end.

## Read

1. `git fetch origin`. Read `CLAUDE.md`, then the `CLAUDE.md` files of your folders.
2. Read the difference for your area: `git diff dfb1e91b7 origin/main -- <paths>`. Leave out tests, generated files and docs. Read the code around each change too, and every caller of a function whose behaviour changed.
3. Look at `gh pr list`. Leave alone what an open pull request already repairs.

## Look for

- An ordinary player who cannot sign in, make a character, enter the game, move, speak, pose, or see what the others do.
- Lost or damaged data: a write that overwrites, a delete that takes too much, text a player wrote that disappears.
- Old rows meeting new code. The live database was written by the old version. Look for a column, a cache, a stored word or a stored session that the new code reads differently or no longer understands.
- Something shown to a player who must not see it, above all who is behind a mask, who is hiding, and what staff wrote for staff.
- The wrong character acting when one player has two characters open in two tabs.
- A crash (HTTP 500), a request without an end, a page that stays blank, a query for each row of a list that grows.
- Two players or two tabs doing the same thing at the same moment.
- A change that repaired one door and left another door to the same thing.

Style, wording and things that could be nicer are not findings.

## Prove and repair

- A finding counts only when a test shows it. Write a journey test (`src/integration_tests/`, `JourneyCase`) or a vitest test on the real component, and see it fail for the right reason. Never mock an internal function. What you cannot show, report as unproven, with the file, the line, and what a player would do to meet it.
- Repair what you proved, all in ONE pull request. Reuse what is there. At most 15 files. No migration, no new model, no new setting: report such a finding and leave it.
- Mark each test `@tag("regression")` and begin its docstring with "Regression for" and what was wrong.
- Update the page in `docs/systems/` and the row in `docs/testing/journeys.md` if the behaviour changed.
- Run only the test files you changed. Never `just regression`, never a whole app. GitHub runs everything once the pull request exists.
- Run ruff check, ruff format, `uv run pre-commit run ty --all-files`, `python3 tools/lint_player_copy.py`, and for the frontend `pnpm typecheck` and `pnpm lint`. After a changed serializer run `just gen-api-types`. After a changed service signature run `uv run python tools/introspect_models.py > docs/systems/MODEL_MAP.md`.
- Commits end with: `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`

## The pull request

Open it as a DRAFT, base `main`, branch `claude/audit-<key>`. No proven finding means no pull request. The body starts with "## At a glance": one bullet for each repair, told with "Previously" and "Now". Then `No issue: found in the audit before the deploy` alone on a line. Then `No visual change: <reason>` alone on a line, or a picture spec in `frontend/e2e/evidence/`. Then a <details> block with the failing and the passing output. Short plain sentences, no question marks. End with: 🤖 Generated with [Claude Code](https://claude.com/claude-code)

Never write close, fix or resolve before a number like #5843 inside a sentence. The repository is public: say what was repaired, never how somebody could misuse a gap. A finding about privacy or permissions that you could not repair goes in your report only. Watch the checks with `gh pr checks` until they are done and repair what is red. Do not subscribe to the pull request. Do not merge, approve or enqueue anything, and do not take it out of draft.

## The report

Your last messages are the report. Write ONE message for each finding, each under 800 characters: what a player or staff member does, what goes wrong, how bad it is (stops the deploy, repair soon, small), the file and line, and proven or unproven. Then one last message under 800 characters: the pull request number and head commit, which paths you read in full, and which you did not get to. Be exact about what you did not read.

## Areas

- `combat`: src/world/combat src/world/vitals src/world/battles src/world/conditions src/world/checks src/world/standoffs src/world/companions src/world/mechanics src/world/captivity src/world/predators src/commands/combat_maneuvers.py src/commands/battle.py
- `scenes`: src/world/scenes src/world/narrative src/world/dreams src/world/consent src/world/journals src/world/messengers src/world/relationships src/world/tidings src/world/templates src/flows src/commands src/core/message_text.py src/core/outgoing.py src/evennia_extensions/nicks.py
- `server`: src/server src/typeclasses src/evennia_extensions src/core src/web/api src/web/webclient src/web/*.py src/world/registration src/world/game_clock infra .github/workflows/standup.yml pyproject.toml. Also what the first start after the deploy does, and what happens to players who are signed in while it runs.
- `actions`: src/actions
- `missions`: src/world/missions src/world/tasking src/world/predicates src/world/npc_services src/world/clues src/world/seeds src/world/staff_inbox
- `stories`: src/world/stories src/world/gm src/world/events src/world/justice src/world/societies src/world/projects src/world/ceremonies src/world/secrets src/world/progression
- `magic`: src/world/magic src/world/covenants src/world/pacts src/world/worship src/world/forms src/world/skills src/world/classes src/world/distinctions src/commands/ritual.py src/commands/ritual_adapters.py
- `creation`: src/world/character_creation src/world/character_sheets src/world/roster src/world/traits src/world/codex src/world/species src/world/tarot src/world/apartments src/world/estates src/world/buildings src/world/locations src/world/areas src/world/room_features src/world/instances src/world/migrations
- `goods`: src/world/items src/world/currency src/world/agriculture src/world/ships src/world/travel src/world/tavern_games src/world/assets src/web/admin and the pages frontend/src/trade frontend/src/market frontend/src/inventory frontend/src/org_books frontend/src/estates frontend/src/buildings
- `client`: frontend/src/game frontend/src/hooks frontend/src/store frontend/src/lib frontend/src/components frontend/src/scenes frontend/src/evennia_replacements frontend/src/App.tsx frontend/src/main.tsx frontend/src/narrative
- `player-pages`: frontend/src/character-creation frontend/src/character_sheets frontend/src/roster frontend/src/home frontend/src/mail frontend/src/journals frontend/src/events frontend/src/boards frontend/src/consent frontend/src/boundaries frontend/src/almanach frontend/src/codex frontend/src/help frontend/src/tables frontend/src/progression frontend/src/kinship frontend/src/realms frontend/src/relationships frontend/src/renown
- `play-pages`: frontend/src/magic frontend/src/combat frontend/src/battles frontend/src/rituals frontend/src/missions frontend/src/stories frontend/src/covenants frontend/src/world-builder frontend/src/staff frontend/src/gm frontend/src/gm-adjudication frontend/src/reclamation frontend/src/sheet_update_requests frontend/src/actions frontend/src/checks frontend/src/dreams frontend/src/worship

## Rehearsal of the deploy (key `rehearsal`)

This session reads less and does more. Work on a throwaway Postgres database (`alter database <name> set jit=off`, and start the server once before seeding).

1. Check out `dfb1e91b7`, start it as production does, seed it, and play for a while: two players and one staff member, each with a character, in a scene; poses, a letter, an unfinished character draft, a mission in progress, a fight in progress, a covenant, an item for sale, a second character on one account. Keep one browser signed in.
2. Upgrade the same database in place to `origin/main`, the way `.github/workflows/standup.yml` and `infra/ansible` do it: read which steps run, in which order, and what is restarted (the Portal too). Do the migrations and the start-up steps with the players still connected.
3. Carry on with everything from step 1. Everything must still be there and still work: the signed-in browser, the draft, the mission, the fight, the scene.
4. Then go back to `dfb1e91b7` on the upgraded database, as a rollback would, and say what no longer works.
5. Do steps 2 and 3 once more, to see that a second deploy after a rollback works.

Prove, repair and report as above.
