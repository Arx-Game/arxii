# CLAUDE.md

Guidance for Claude Code (claude.ai/code) working in this repo. **Invariants live
here; procedures and reference live in skills and docs — load them when the task
calls for it.** Full command reference: `docs/dev-commands.md`.

## Agent Communication

**Questions in user-facing text must be unambiguous.** Any sentence you show the
user that ends in `?` must either be issued through `AskUserQuestion` (the answer
is required to proceed) or be restated as a statement when it's rhetorical
self-direction (e.g. "Checking whether the skill expects a reviewer dispatch
step." — not "Does the skill expect a reviewer dispatch step?"). When in doubt, no
`?` in user-facing text outside `AskUserQuestion`.

**Heavy replies to the owner are checked by a script before they are sent.** Pipe
a reply through `python3 tools/hooks/prose_complexity.py -` when it carries a
question or a decision or runs past a few sentences. The script takes under a
second and costs no tokens. Rewrite each sentence it lists if a plainer version
exists, and never chop one into fragments to lower its score. Short status lines,
Fable-family sessions and subagents skip it. Text that lasts (issue titles and
bodies, specs, PR bodies and demos) also goes to the `plain-prose-reviewer` agent
(Haiku, `tools/agents/`) in every session. A Fable-family session runs it too. See
`issue-to-merged-pr` Step 2 and `demoing-a-feature`. A
PreToolUse hook runs the same script on every `gh issue`/`gh pr` create, edit or
comment and shows its advice; it never blocks the command.

**Write rules and claims as full sentences, and name things in words.** A heading,
bullet or table cell that states a rule or a claim is a full sentence in which a
person or thing does something. Do not use a clipped phrase that packs a clause,
such as "a rule hinted at instead of stated", which leaves the reader to rebuild
the missing subject and verb. Do not coin a label or code ("Ruling 1", "Slice A3")
and then use it as shorthand: say what the thing is, or define the label where it
is first used. Names, numbers and issue or PR numbers stay short. Do not hang a
clause on a comma with a participle ("one catalog, bought with points a thread
earns"): write the sentence in which something does something. Do not address
the reader or the player where nobody else is in the picture ("Yours", "yours
to spend"): name the state or the thing ("Owned"). Name a role by its role
("player"), not by a possessive pronoun ("hers").

**A title says what kind of change it is, and a change is told as before and
now** ("Character creation fixes and cleanup"; "Previously X. Now Y."). Examples
are in the `github-operations` skill, rules 8 and 9.

## Tool & Subagent Sequencing

**Repo-mutating operations (`git`, `rm`, `Edit`, `Write`, and implementer
subagents) run strictly sequentially — one per message, verify the result
before the next.** Parallelism is only for read-only fan-out (greps, reads,
Explore/research agents), plus up to three implementers sharing a worktree under
the conditions in the first bullet below. The incidents behind every rule here
live in `docs/agent-harness-notes.md`; read that when a rule seems arbitrary.

**Which machine you are on decides how much of this applies.** Check
`grep MemTotal /proc/meminfo` once per session. Under 8 GiB (the solo laptop:
6 GB VM, 4 GiB app container) it is one agent, strictly sequential: no
implementer waves, no subagent runs a suite, typecheck or build, and work
happens on a branch in the main checkout (`start-work.sh` does this itself;
`ARXII_BRANCH_IN_PLACE=1|0` overrides the memory test). At or above 8 GiB (the
workstation) the wave rules below apply as written.

- **Implementers sharing a worktree: the commit hook is the control, not
  serialisation (#3814, ADR-0296).** The installed hook
  (`tools/githooks/pre-commit`, via `just install-git-hooks`) checks staged files
  without clearing the worktree; pre-commit's own hook does not. Up to three
  implementers may share one worktree when:
  - their plan tasks' `**Files:**` lists do not intersect. Tasks that share a
    file, or need another task's output, stay serial;
  - each dispatch names the sibling agents and their file lists, and an agent
    that needs a file outside its own list messages that sibling (`SendMessage`)
    before touching it;
  - each commits only its own files with a pathspec commit,
    `git commit -m <msg> -- <files>` (after `git add -- <file>` for a file git does
    not track yet), with every path typed out, never computed by an array, loop,
    `xargs` or `$(...)` (Claude Code stops those for a person's approval even in
    bypass mode); never a plain `git commit`, `git add -A`, `git add .` or
    `commit -a`, and never `git stash`, `git checkout <path>`, `git restore` or
    `git reset`. If a sibling's commit holds `index.lock`, wait and retry; never
    delete it. If the hook says an auto-fixer changed a file, re-run the same
    commit;
  - each commits with `SKIP=ty,typescript` and runs no test suite or build. The
    coordinator runs `uv run pre-commit run ty --all-files` and
    `uv run pre-commit run typescript --all-files` once before pushing, then the
    scoped fast tier one branch at a time. `check-type-annotations` stays on.

  Serial dispatch still verifies each commit landed (`git log -1`) before the
  next; a concurrent wave verifies that every implementer's commit landed and names
  only that implementer's files (`git show --stat <sha>`) before the next wave.
- **Batched mutating tool calls cascade-cancel**: when one call in a parallel
  batch errors or hits an approval prompt, the harness cancels every sibling
  in that batch, and most of the intended work silently doesn't run.
- **Order every implementer dispatch "commit, THEN test", and pass an explicit
  `timeout` (e.g. `600000`) on any long test call.** The Bash tool
  auto-backgrounds anything past its 120-second default, and a background
  completion only ever wakes the main loop, so a subagent running a long suite
  dies silently waiting for a notification it never chose to wait for (#3652,
  after three sessions of stalls in #1909 and #2698). Telling it not to
  background does nothing; ordering is the control. Put this in every
  implementer/fix dispatch:

  > Commit as soon as the code change is complete and the fast oracle passes,
  > BEFORE running the long app suites. Commit any test fixes as follow-ups.

  Recovery when it still matters: **resume it with a message** ordering it to
  re-run the checks in the foreground and commit before ending its turn.
  Corollary: a subagent usually should not run a whole-app suite at all. CI is
  the regression gate, so have it prove the change with the narrowest fast
  oracle, commit, and let CI do the sweep.
- **Subagent dispatch prompts must anchor the worktree.** A subagent's FIRST
  action must be `cd <worktree>` then `pwd` + `git status --short`, verifying
  branch and tree before any edit; every path it edits and every test it runs
  must live inside the worktree. An absolute path in the prompt is not enough
  (near-miss on #2029).

Destructive or approval-gated git operations (`reset --hard`, force-push) go
alone in their own message. Never cite an issue/PR number that wasn't read
back from the creating command's own stdout.

## Git Workflow

- **Never work directly on main.** Branch first: `git checkout -b feature-name`.
  After a squash-merge: `git checkout main && git pull && git branch -D feature-name`.
- **Finishing a branch always means push + open a PR — never a local merge.** When a
  skill (e.g. `superpowers:finishing-a-development-branch`) offers a menu of
  merge/PR/keep/discard, skip straight to push + PR without asking; only ask if the
  user wants to keep-as-is or discard instead. This follows from the merge-queue rule
  below (a local merge bypasses CI and the queue entirely) — don't re-ask it as an
  open question each time.
- **`main` uses a merge queue (#991; see ADR-0021).** Once a PR is green, **enqueue it**
  (`gh pr merge --auto --squash`, or `enqueue-pr.sh` in the `issue-to-merged-pr`
  skill) and stop — do not re-sync with main or merge by hand. The queue
  re-tests the PR on top of the latest main and merges in order; a human
  approval is the only remaining gate. **Since the single-app collapse
  (#2906), any two migration-bearing PRs always collide** (one number
  sequence, one `max_migration.txt`). CI fixes the routine case: when the PR's only
  conflict is `max_migration.txt` and its migrations are one linear chain, the
  `migration-conflict-rebase` workflow renumbers them after main's tip, proves it,
  pushes and re-arms the queue (#4879, ADR-4879). Pull its commit. If it has not
  run and `max_migration.txt` is the only conflict, run `just
  migration-rebase-like-bot`: the same transform under your own identity, so a
  review report on the PR still carries forward (#5254). When it refuses (its PR
  comment says why), fix the collision with `arx manage rebase_migration arxii`,
  then refresh any visual review
  (leave `max_migration.txt`'s conflict markers IN - the tool reads them, and it
  renames YOUR side: it reads `MERGE_HEAD` to tell a merge from a rebase and
  swaps the sides itself, so never swap them by hand; a hand swap double-flips
  it and renames main's migration instead, 2026-09-15), push, re-enqueue; see the
  `issue-to-merged-pr` skill's ci-merge-queue-gotchas reference for the full
  recipe. Never hand-renumber. A chain-regeneration PR (ADR-0276) collides
  with every migration-bearing PR by construction: rerun `just
  regenerate-migrations` in a fresh worktree from the tip of `main` and
  force-push; never rebase it. **Cut it only from a commit production has
  already deployed** (the last green "Stand up infra" run's SHA): a migration
  production has not recorded leaves the outgoing generation partially recorded
  and the `migrate` guard refuses the next deploy (2026-09-06; recovery is two
  presses of the button's `ref` input, `infra/README.md`). Since
  #2906 collapsed every first-party app into one (`arxii`), there is exactly
  one `max_migration.txt` sentinel repo-wide (`src/world/migrations/`), not
  one per app - any two branches that both add a model or field now land in
  that same file, so this collision is more likely, not less; the fix is the
  same either way (see ADR-0195).
- **No `cd &&` compound commands.** Use `git -C /path <command>` for git, or
  absolute paths / a tool's own directory flag otherwise. (A Windows-host
  permission quirk; dated entry in `docs/agent-harness-notes.md`.)
- **Worktrees on the workstation; a branch in the main checkout on the solo
  laptop** (the machine test is in "Tool & Subagent Sequencing"). On the
  workstation always work in a git worktree under `.claude/worktrees/` (the
  `arxii-worktrees` named volume in the devcontainer), never in the main
  checkout; the `using-git-worktrees` skill creates it automatically, and
  `start-work.sh` does the same. Never put a worktree anywhere else: other paths
  land on the slow 9p bind mount, where a worktree's `uv sync` takes ~10 min
  instead of <1 s via hardlinks from the colocated `UV_CACHE_DIR`. On the laptop
  one sequential agent gains nothing from isolation and the main checkout's
  `.venv` is a named volume too, so `start-work.sh` checks the branch out in
  place; reserve a laptop worktree for a genuine second checkout (a regen PR).
  Never work directly on `main` on either machine; see
  `docs/devcontainer-setup.md`.
- **`gh` discipline** (see the `github-operations` skill): take new issue/PR
  numbers from the URL the create command returns — never compute `N+1` (issues and
  PRs share one counter); verify number↔title before any mutation; keep issue/PR
  writes one-per-message. Never put close/fix/resolve before a `#N` inside a sentence
  in a commit or PR body: GitHub closes `#N` on merge, even after "do not". Five issues
  and PRs were closed that way (#4903). Close deliberately, on a line of its own
  (`Closes #N`, `- Fixes #N: what`). A `commit-msg` hook and the PR-body CI step reject
  the prose form. Read-only
  `gh api` calls are fine. Branch protection on
  `main` plus the maintainer PAT scope are the safety rails.
- **End-to-end issue → merged-PR work:** use the `issue-to-merged-pr` skill (branch
  creation, PR opening, CI watching, post-merge cleanup). Outside it, plain
  `gh pr create` is fine.

### Spec review happens on the issue, gated by labels

New feature specs live in the **GitHub issue body** (between `<!-- spec:start -->`
and `<!-- spec:end -->`), not as committed files (see ADR-0020). (Pre-convention specs still live
in `docs/superpowers/`; being triaged — see #660.) The `issue-to-merged-pr` flow
drafts the spec, flags the team, then **stops** until a human org member approves.
**Labels are the source of truth:**

- `status:spec-draft` — writing the spec into the issue body
- `status:spec-review` — spec posted; awaiting approval (agent has exited)
- `spec:approved` — **member-only gate.** On our public repo only Triage+ org
  members can apply labels, so this label *is* the authorization boundary.
  **Agents MUST NEVER apply `spec:approved`** — hold the PAT but self-restrain and
  only poll for it.
- `status:implementing` — approved; building toward a PR (normal code review).
  There are two exceptions. A clearly bounded issue carrying exactly one complete
  `<!-- discovery:lane=lightweight;state=complete -->` marker outside the spec
  markers. A slice of an approved spec: one `Slice N of #M` line before the spec
  markers, valid only while #M is open and carries `spec:approved` (the member
  gate is on the parent; ADR-4447-A). Slices exist only for parallel builds; an
  approved spec otherwise ships as one PR (ADR-5072). The validator and issue-to-merged-pr skill
  must accept no other marker-based bypass, and a slice never writes a lightweight
  marker to pass.

Standard and heavyweight discovery starts with a **grilling session**
(`tools/skills/grilling-session/`): the maintainer talks the design through in
their own words and the agent asks open questions and records rules with quotes,
before any option or drafted brief is put in front of them. A menu of discrete
decisions implies the direction is already set (owner ruling 2026-11-21).

Discovery markers record the collaborative product gate before the technical spec:
`lane=lightweight|standard|heavyweight` and
`state=complete|awaiting-stakeholder`. They stay outside
`<!-- spec:start -->` / `<!-- spec:end -->` so spec rewrites cannot erase or
rewrite discovery state. Standard/heavyweight work still requires
`spec:approved` after the stakeholder-owned PRD and technical spec are complete.
Comments never gate (anyone can comment on a public issue). Labels + assignment +
close state also drive the **Project board** automatically (see
`docs/project-board-automation.md`) — change the label/assignment; don't hand-move
cards. The `superpowers:writing-plans` output is ephemeral (worktree-only, never
committed).

## Architecture Overview

Arx II is a **web-first multiplayer RPG** on the Evennia framework. The React
frontend is the primary game interface — design every feature for modern web UX
(interactive components, visual feedback, responsive layouts). Telnet/MUD access is
a secondary compatibility goal, **not** the design target: do not design features
around text-command-and-response patterns.

The backend is **action-centric**: both the web frontend (WebSocket / REST
dispatch) and telnet commands converge on `action.run()`. An `Action`
(`src/actions/`) owns its prerequisites (permission checks) and execution, calling
**service functions** (`src/flows/service_functions/`) for state changes. Game logic
lives in actions and the service functions they call; commands are a thin
telnet-compatibility layer with no business logic. **Flows** (`src/flows/`) are a
separate reactive layer — triggers run flows in response to emitted events (e.g.
condition decay, reactive effects).

For each layer's detail, read the code-adjacent app guides (also loaded when you
work in those dirs): **`src/actions/CLAUDE.md`** (action lifecycle, enhancements,
effects), **`src/commands/CLAUDE.md`** (telnet layer), **`src/flows/CLAUDE.md`**
(flows, triggers, object states). Custom typeclasses live in `src/typeclasses/`;
server config in `src/server/`. Python 3.13+ (mise), Node 20, `uv` for deps; env
file `src/.env`; Django commands run from `src/`.

## Where to Look (consult before starting)

- **Roadmap** — `docs/roadmap/ROADMAP.md` before starting a new system/feature
  (status, design principles, per-domain constraints, MVP gaps; domain stubs like
  `docs/roadmap/combat.md` go deeper).
- **Systems index** — `docs/systems/INDEX.md` before features touching multiple
  systems (existing models, key functions, integration points, reusable patterns;
  per-system docs like `docs/systems/magic.md` go deeper). Prevents reinventing
  existing functionality.
- **Model map** — `docs/systems/MODEL_MAP.md` for cross-app FK relationships and
  service-function signatures. Auto-generated; regenerate after major model changes
  via `uv run python tools/introspect_models.py > docs/systems/MODEL_MAP.md` (the
  script prints to stdout — the redirect is required, not optional).
- **Django development** (models, views, APIs, tests) — `django_notes.md`.
- **Evennia migration quirks** — `docs/evennia-quirks.md`. Use `arx manage
  makemigrations` (custom command that prevents phantom Evennia-library migrations).
- **Decision log** — `docs/adr/README.md` before changing architecture, a
  pipeline/contract, models, or a design tenet; an ADR records *why* a decision was
  made and the alternative that was rejected. Don't re-litigate a recorded decision.
- **Glossary** — `AGENT_GLOSSARY_MAP.md` (+ the app's `AGENT_GLOSSARY.md` next to its
  code) before designing or naming anything; use the canonical terms, not the
  `_Avoid_` synonyms.

### Decisions & Vocabulary

ADRs (`docs/adr/`) hold the *why* behind hard, surprising, traded-off decisions and
the rejected alternatives; the glossary (`AGENT_GLOSSARY_MAP.md` → per-app
`AGENT_GLOSSARY.md`) holds the canonical ubiquitous language. The
`domain-glossary-and-adr` skill keeps both current; `design-vocabulary` and
`architecture-cleanup` enable periodic deepening. (Note: "module" stays a code
unit — it is NOT redefined to mean "component".)

## Docs Are Directives — Keep Them in Tandem

In the agentic era, docs are **directives that you and other agents act on**, not
commentary. A stale doc actively misleads — it is worse than no doc, because it is
trusted. So **a change is not complete until the docs that describe it change in the
same PR.** When you change behavior, architecture, a pipeline/flow, models, APIs, or
service-function signatures, update the docs that describe them as part of the work:

- **System doc + index** — update `docs/systems/<system>.md` and
  `docs/systems/INDEX.md` when you add/rename/remove models, services, enums,
  exceptions, or endpoints.
- **Model map** — regenerate `docs/systems/MODEL_MAP.md`
  (`uv run python tools/introspect_models.py > docs/systems/MODEL_MAP.md`) after
  model/FK or service-signature changes.
- **Architecture doc** — update the relevant `docs/architecture/*.md` (including its
  diagrams) when you change a pipeline, contract, or flow it documents.
- **Roadmap** — mark the relevant `docs/roadmap/*.md` and record *what was built*.
- **Decision log** — when you make a hard-to-reverse, surprising, real-trade-off
  decision, record it as a one-paragraph ADR in `docs/adr/` in the same PR; when you
  reverse one, mark the old ADR superseded.
- **Glossary** — when you add, rename, or remove a domain term, update the app's
  `AGENT_GLOSSARY.md` (+ the root `AGENT_GLOSSARY_MAP.md`) in the same PR.
- **Fix-on-sight** — if you touch code a doc describes and find the doc already wrong,
  correct it at the source in the same PR (use the `verify-against-code` skill's
  `[BUILT & WIRED]` / `[BUILT, NOT WIRED]` / `[ABSENT]` labeling).

This does not contradict "code is the source of truth" (see Anti-Reinvention): code
is what's *true*; this invariant keeps the docs *trustworthy enough to be directives*.
A change may legitimately need no doc update — but decide that deliberately, per the
list above; don't default to skipping.

## Anti-Reinvention — REQUIRED for feature design

**Every feature-design workflow MUST include an explicit "no reinventing the wheel"
pass before the spec is finalized.** Sprawl from parallel
components/dataclasses/enums/helpers is the most expensive failure mode in this
codebase. The core rule: **existing code is the source of truth; docs (INDEX,
MODEL_MAP, architecture/roadmap, prior agent summaries) are stale hints.** Before
approving any proposed new surface, verify it against code, state what it is *for*, and
prefer reuse-with-extension over build-new — then present consolidations for
ratification. The `verify-against-code` skill carries the labeling procedure
(`[BUILT & WIRED]` / `[BUILT, NOT WIRED]` / `[ABSENT]`), the ledger format, and the
recurring-traps list. **Use it.**

**Caller-count is not evidence.** "Nothing calls it" is a syntactic observation standing
in for a semantic question, and on an open consumption surface — a model field, a
`TextChoices` member, an authored config row, a public service function — the real
consumer is routinely a generic evaluator, a fixture, an admin form, or a staff member
filling it in. So **"no production callers" is never a complete finding**: it is
followed by *"and here's the gap where we'll wire it up"* or *"and here's what it's
for,"* or it does not go in a ledger, a spec, or an issue. Any claim that a surface is
dead, vestigial or safe to remove states its role and what breaks without it, and a
caller-absence your own change creates is not evidence at all. Removals get the same
ledger treatment as additions (see the skill's removal table and `intent-provenance`).

## Fold In, Don't File

Trivial review-surfaced gaps (a missing test, a dedup, a wiring nit) get fixed in
the current branch/PR now or dropped — never filed as a follow-up issue, no
exceptions. File only for something substantial enough to need its own PR
(separable system, scope beyond the current issue, a design question needing a
human call), with the reason stated in the issue body. Overrides any skill step
that says to file a follow-up — see `issue-to-merged-pr`'s SKILL.md for detail.

**An approved spec ships as one PR that closes its issue** (ADR-5072). The
spec's numbered scope items are the build order inside that PR, not child
issues. Slices (`Slice N of #M`, each its own PR) are used only when they can be
built in parallel: independent files, and no slice needing another's output.
Sequential slices buy nothing and slow us down (owner rulings 2026-11-08 and
2026-11-11). A gate inside the work, such as a demo the maintainer approves
before one part is built, is a pause inside the same PR, not a reason to split.

**Work with no decision left in it never waits on the maintainer.** When the
approved spec or recorded rulings already say what a piece of remaining scope
is, it is built in the same PR without a new approval. The work stops only at a
real design fork, and there the agent interviews the maintainer with the concrete
choice instead of filing a question and walking away (owner ruling 2026-10-31,
after #4822 and #4823). Detail in `issue-to-merged-pr` Steps 2 and 9.

**Ask before filing a new capability.** Sort every candidate filing first. A
**bug** is something built that behaves wrongly, or an authored field or row
the code ignores: the field existing shows the intent, so file it after the
`verify-against-code` check. A **new capability** is something nothing in the
game promises yet, the shape an audit produces as "X can't happen" or "NPCs
have it, PCs don't". An absence can be deliberate and only the maintainer
knows which, so ask first, in one plain sentence phrased as the feature
("Should player characters get haste effects that grant extra actions?"), and
file only on a yes. Subagents and workflows never file a new capability; they
return it to their coordinator as a question. #4574 (a PC acting twice in a
round) was filed from an audit, passed every code check, and was an
anti-feature (ADR-0003).

## Reviewer Agents — every production defect gets one

**When a defect reaches `main` or production, the fix PR also adds a reviewer agent
for its class** (`tools/agents/`, symlinked into `~/.claude/agents/` at container
create; `.claude/` is gitignored, so `tools/agents/` is the tracked home). The test
is recurrence shape, not severity: could an agent make this same mistake next week
while following the rules as written. If yes, the rules are the problem and a
reviewer that reads the actual diff is the fix. Pair it with a mechanical check
where one exists — the agent catches the shape, the linter catches the instance.
See `tools/agents/README.md`.

**Migrations are the worked example and are non-optional: any migration generated
or edited MUST be reviewed with the `reviewing-migrations` skill (or the
`migration-reviewer` agent) before it is committed.** `migrate --noinput` runs
unattended on every converge and CI only ever migrates an empty database, so the
failures that matter are invisible to it.

**Demo fidelity is the second worked example, equally non-optional: when an issue's
spec carries a demo link, the `demo-fidelity-reviewer` agent MUST compare the built
surface against that demo before the PR opens.** The demo *is* the approved design
and no other gate ever reads it again. #3660 shipped an admin page with none of its
demo's form rows, chips, submit row or rail and no rule for any of its own class
hooks, past nineteen green tests. **And when the finding is about styling, the
assertion is that a rule REACHES the page, never that a class name appears in the
markup** — the first fix for that page emitted admin's exact markup and still
rendered unstyled, because `admin/css/forms.css` is linked by `change_form.html`
only and a page extending `base_site.html` has to link it itself (#3667).

## Database & Code Quality Invariants

**The production database is durable and holds the only copy of our content.** As of
alpha (2026-08-26) it is not a dev convenience, not reconstructible from the repo, and
not disposable — see ADR-0237 and ADR-0238. Durability is two-tier:

- **Authored content is irreplaceable.** Codex entries, lore prose, techniques,
  traditions, conditions, check types, catalogs, grid rooms — everything staff writes
  lives *only* in the database. Fixtures are gitignored, and repo seed data is
  clone-bootstrap/E2E scaffolding, not a copy of the corpus. The content repo still
  exists and may still be written to, but it is downstream now — never a source the
  database is populated from (ADR-0238). There is nothing to reload from. Dropping an
  authored column loses the text.
- **Alpha play state is resettable** (characters, sheets, XP, scenes, encounters) —
  declared so to players, and the only reason this is a two-tier rule.

What that requires of you:

- **A `RemoveField`/`DeleteModel` on an authored-content table must declare its data
  disposition in the PR** (ADR-0237): *restructure* — a `RunPython` in the same
  migration carries the data across, and this one is mandatory; *deliberate discard* —
  stated and signed off, recoverable only from backup; or *empty in production* — a
  claim to be checked against prod, never assumed from a dev database. `RenameField`
  is not data loss (the data survives) though it is still flagged on the separate
  rollback-compatibility axis. Deploy runs `migrate --noinput` unattended on every
  converge, so the merged migration *is* the destructive act — PR review is the only
  gate between it and production data.
- **Never run a content load against a populated database** —
  `build_content_fixtures.py --load`, the admin's "Load private content repo", or the
  Big Button's content phase. They are for empty databases only; a load silently
  overwrites every authored row whose `written_by` is unset (ADR-0201 freezes only
  credited rows). Writing *to* the content repo, and exporting DB→repo, stay fine.
- **Never drop, flush, or destroy any database** — dev or production. The dev database
  holds fixture and test state that is expensive to rebuild; production holds the
  corpus. `restore.sh` and `pull-prod` are the sanctioned destructive tools and both
  demand an explicit overwrite flag.
- **Anything you do with production access is real.** Prod SSH (`arxops`) is
  deliberately Postgres-less (`docs/operations/ops-access.md`); if you find yourself
  reaching past that scope, stop and hand it to a human.

Database design:

- **No JSON fields** (see ADR-0007). Each setting/configuration is a proper column
  with validation and indexing. Use foreign keys, real data types, DB constraints —
  all data queryable with standard Django ORM.
- **Avoid direct FKs to ObjectDB.** Evennia's ObjectDB is a generic base for all
  game objects; an FK to it is almost always too broad. Use a specific model
  (Persona, RosterEntry, CharacterSheet, RoomProfile). Ask: "could this be a vase of
  flowers?" Only use ObjectDB when the FK genuinely needs any object type. Same rule
  applies to service-function parameter annotations — both are enforced by
  `tools/lint_objectdb_param.py` (`objectdb-param` hook): `# noqa: OBJECTDB_PARAM`
  suppresses a signature, `# noqa: OBJECTDB_FIELD` a model relation field (allowed in
  the comment block directly above it, where the rationale belongs). A keeper without
  a stated reason is indistinguishable from an oversight — always say why. Lint scope
  expands one app at a time (the `files:` regex in `.pre-commit-config.yaml`); new code
  in in-scope modules must pass clean.
- **RoomProfile and CharacterSheet share ObjectDB's pk** (both are `primary_key=True`
  O2Os onto it). A retarget off ObjectDB is therefore column-value-identical, and any
  caller holding an ObjectDB can filter a retargeted FK with `field_id=obj.pk` instead
  of fetching the profile/sheet first.
- **FK direction — depend specific→general** (see ADR-0010). When a link joins two systems, decide
  which side the FK belongs on *deliberately*: it lives on the more specific/dependent
  system and points at the reusable primitive, **never** on the primitive. Don't anchor
  it on whichever app you happen to be editing — a general model (e.g. `Secret`) must not
  end up importing every system that references it. (e.g. `CharacterDistinction.secret →
  Secret`, so `secrets` stays dependency-free while consumers point into it.)

Code quality (always-on; full list in `django_notes.md`):

- **No relative imports** — absolute only (`from world.roster.models import Roster`).
- **Never an em/en-dash in a name, key, slug or natural key.** Ruled 2026-08-03: a name
  *is* a lookup key here (the dominant pattern is an exact
  `Model.objects.get(name=...)`), and an em-dash is not on anyone's keyboard — so the row
  becomes unfindable by player search, staff admin and hand-authored fixture references
  alike, and `get_or_create` on the hyphenated spelling silently creates a **duplicate**.
  Use a hyphen. Enforced repo-wide by `tools/lint_identifier_dashes.py`
  (`identifier-dashes` hook) over both Python identifier strings and fixture identity
  fields; `# noqa: IDENT_DASH` suppresses, and must say why. This is a *correctness* rule
  and is distinct from the softer prose/AI-voice em-dash rule, which lives in the deslop
  skill and covers `description`-style fields only.
- **Never edit dependency code.** `site-packages` (Evennia included) is read-only; every
  linter, quality sweep, or fix pass must exclude Django apps we don't own — flag an
  upstream problem, never "fix" it in the vendored copy. Worktree venvs hardlink from
  the shared uv cache, so a venv edit silently poisons the cache and resurfaces later
  as impossible same-locked-rev-different-bytes failures (admin.E038 incident,
  2026-07-17: an admin sweep added `autocomplete_fields` to Evennia's own admin).
- **No Django signals** — explicit, testable service-function calls instead (see ADR-0009).
- **No per-request memos on views, serializers or requests** (see ADR-0260). Account
  data is a `cached_property` on the `Account` typeclass, cleared through
  `related_cache_fields`; request data is an explicit argument (a serializer
  `context=`, or `validated_data` for a row a serializer resolved while validating)
  or attached once by middleware. Both spellings are rejected: the class-level
  `_thing: T | None = None`, and the lazy `if not hasattr(self, "_thing"):
  self._thing = ...` inside a method. Enforced by `tools/lint_view_memo.py`
  (`view-memo` hook); `# noqa: VIEW_MEMO` suppresses and must say why. The same
  instinct on a **model** is worse, not better: models are idmapper-shared, so a
  memo there outlives the request and answers every later one with the first
  request's result (`CharacterDraft.get_stage_validation_errors`, #3622).
- **A migration is schema-only or data-only, never both.** Django runs one migration
  in one transaction; PostgreSQL queues a deferred FK trigger event per row written
  and refuses `ALTER TABLE` while any are pending, so a `RunPython` followed by a
  schema operation dies with `cannot ALTER TABLE ... because it has pending trigger
  events`. It passes CI (no rows to touch on a fresh database) and fails on the
  production converge - `0220_upbringings` broke a deploy this way on 2026-09-04.
  Where data has to move, use expand/migrate/contract: add columns in one migration,
  copy in the next, drop in a third. Enforced by `tools/lint_migration_ddl_dml.py`
  (`migration-ddl-dml` hook); its grandfather list is closed, so a new violation gets
  split, never listed.
- **Data migrations are required where authored content is at risk** — a `RunPython`
  backfill accompanies any migration that drops or renames an authored-content column,
  in its own migration in the same PR (see ADR-0237, which supersedes ADR-0013).
  Play-state tables still need none. First check there is anything to carry: a column
  holding one value across every row is a constant, so it is an `AddField(default=...,
  preserve_default=False)`, not a backfill.
- **Preserve every database** — never drop/flush/destroy dev or production (see the
  durability invariant at the top of this section).
- **PostgreSQL only (production)** — use PG features directly (CTEs, materialized
  views, `DISTINCT ON`, JSONB); no DB-agnostic workarounds (see ADR-0012).
- **100-char line limit.** Use `.env` for configurable settings.

The full standards (type annotations + `ty`, model-instance preference, avoid dict
returns, `types.py`, `Meta.ordering`, inheritance-over-protocols, denormalization,
`TextChoices` in `constants.py`, no-queries-in-loops, no-management-commands,
no-backwards-compat, `# noqa` policy + custom-linter tokens) live in `django_notes.md`.

### Django & API specifics

- Use `TextChoices`/`IntegerChoices` for model field choices.
- All ViewSets must have filters, pagination, and permission classes. One ViewSet
  per related-model CRUD; no implicit first-item selection; validation in
  serializers, permissions in permission classes; never `str(exc)` in responses.
  Full rules: "ViewSet & API Design (Standards)" in `django_notes.md`.
- Use FactoryBoy for all test data with `setUpTestData`; focus tests on application
  logic, not Django built-ins. The `django_get_or_create` gotcha (silently drops
  non-lookup kwargs when the row pre-exists) + the `_create` fix: see `django_notes.md`.
- **A new first-party subsystem is a new sub-package of the existing `world` app,
  never a new Django app.** #2906 collapsed all 66 `world.*` apps (+ the models
  folded in from `actions`/`flows`/`behaviors`/`evennia_extensions`/`web.admin`)
  into one: package `world`, label `arxii` (ADR-0195). A new `world/<name>/`
  sub-package needs its `models.py` added to `world/models.py`'s import
  aggregator (guarded by `world/tests/test_aggregators.py`) and, if it registers
  a `ready()` hook, an entry in `world/apps.py`'s call list. See
  `docs/evennia-quirks.md` for the migration-generation workflow.
- **SharedMemoryModel** (see ADR-0008) — all concrete models use it (import from
  `evennia.utils.idmapper.models`, **never** `evennia.utils.models`). It's the
  identity-map cache: trust it; don't reinvent `resolve_*`/`batch_fetch_*` helpers
  or cache-flushing. See the `sharedmemory-model` skill.
- **Fixtures are NOT in version control** (gitignored via `**/fixtures/**/*.json`).
  Never `git add -f` a fixture; don't write management commands to seed data — use
  Django's fixture system. Seed data is managed separately (admin, shared storage, docs).
  This is *why* the database is the master copy (ADR-0238): no fixture in the repo is a
  backup of authored content, and a fixture you generate locally is a stale snapshot the
  moment staff edits the row. **`loaddata` inserts; it does NOT update idmapper rows** —
  for re-seeding edited data use an upsert path (`load_entries` / `update_or_create`);
  see `docs/evennia-quirks.md` (#946).

## Testing

For bug fixes with a new or updated regression test, follow the [regression evidence workflow](tools/skills/running-tests/SKILL.md#bug-fix-regression-evidence). Run the test on unfixed code and capture the relevant failure before implementing the fix, then capture the same test passing with the fix. Mark that test `@tag("regression")` and begin its docstring with `Regression for #<issue>.`; it stays after the fix. The focused baseline run precedes implementation even when longer suites run after committing.

**Unit tests alone are not proof that a change works** (ADR-4246). Before a PR,
operate the change through the interface a person or caller uses, against isolated
data, and report in plain words what you did, expected, saw, and where the evidence
is (`tools/skills/real-testing/`). An expected result never comes from the code's own
output. A machine that cannot carry the pass gets `BLOCKED: resources`, never a
pass. `evidence-challenge-reviewer` challenges every PR's claims; it is advisory and
a maintainer approval overrides it, but its challenges get real answers.

**Three layers, not coverage** (#3657, ADR-3657): a journey per thing a player
does, on the real seam (`integration_tests.harness.JourneyCase`: `telnet()`
through the command handler, `web()` through dispatch, `api()`), fuzz at those
seams (Hypothesis, `integration_tests/fuzz/`), cross-system integration. A unit
test is written only as the failing-first evidence of a bug fix (ADR-4248); a
rule gets a Hypothesis property whose statement comes from a spec, a docstring
or a ruling. An existing unit test is removed only when a mutation run
(`just mutate`) shows the kept tests catch every change it catches; where they
do not, the property or journey is written first. Never build a `Cmd` and call
`.func()` by hand. The curated journeys live in `docs/testing/journeys.md` and a
PR names the row its change is covered by; `docs/testing/README.md` has the
rubric and recipes.

**Many rules on one situation share one scenario.** Build the situation once in
`setUpTestData`, store only primary keys on the class, flush the idmapper on the last
line of `setUpTestData`, re-fetch by key in accessors, and let each test change one
piece inside its own savepoint. A bug's failing-first test is a variation of that
scenario, never a unit test that repeats it. The boss fight
(`integration_tests/test_boss_fight_scenario_journeys.py`) is the worked example;
`docs/testing/README.md` has the pattern.

**Always use `arx test` or its `just` wrappers** — never `uv run python -m`,
`python manage.py test`, or sourcing venvs. Two tiers: SQLite for fast local
iteration (`just test-fast <app>`), Postgres for parity (`just test-parity` /
`just regression`), which CI runs on every PR.

**Locally, run only the test module you added or changed**, on the SQLite tier,
serially, one app per invocation (`just test-fast <app>.tests.test_module`). Never
the Postgres tier locally, except a `just mutate --tier postgres` run made to retire
unit tests (ADR-4248), and never several apps in one run (that turns on
`--parallel` and can crash the shared devcontainer); the `running-tests` skill
has the detail (#4924).

Then push and **monitor the PR**, fixing what CI catches. **CI is the
full-regression gate**: it runs Postgres and every app on each PR. To understand a
CI failure, read CI's log for that test first.
**Never pipe exit-code-bearing commands (`arx test`, `git commit`) through
`tail`/`head`** — the pipe masks the exit code and buries the OK/FAILED summary
(false-green runs on #947/#948; a silently aborted commit reopened #927). Run
them bare (backgrounded if long) and read the full output. For
the per-app tier table, recipes, `@tag("postgres")` decisions, the `--keepdb`
pitfall, invocation gotchas (`world.`-prefixed test paths, no `-v`, `uv run` for
ruff/pre-commit), and the "never rely on Evennia defaults in service functions"
rule: see the `running-tests` skill.

## Proactive Quality Checks

- **After editing Python:** run the test module you changed on the SQLite tier
  (`just test-fast <app>.tests.test_module`, don't wait to be asked) and
  `ruff check <file>` on changed files.
- **After editing TypeScript:** run `pnpm typecheck` and `pnpm lint` on changed files.
- **Dead-code removal (careful — active development):** check for TODO/FIXME first;
  stubs/empty implementations/unused imports may be intentional placeholders. When
  in doubt, ASK before removing — only remove clearly obsolete code.

## Completing a Unit of Work

- **Update the docs in tandem** — per "Docs Are Directives," sync the
  system/architecture/INDEX/MODEL_MAP docs (and their diagrams) your change affects
  *in this PR*. A code change that leaves its docs stale is incomplete.
- **Update the roadmap** — mark completed phases/items in the relevant
  `docs/roadmap/*.md`; document what was built, not just that it's done.
- **Run the test modules you added or changed** on the SQLite tier
  (`just test-fast <app>.tests.test_module`, one app per run). **Do NOT run
  `pre-commit run --all-files`, a broad `just test-affected`, or `just regression`
  as a precheck; the whole-repo pass can crash this devcontainer** (per-file hooks
  already ran at commit, and CI is the gate). If you must re-run hooks locally,
  scope to the diff: `uv run pre-commit run --from-ref origin/main --to-ref HEAD`.
  That form still clears the worktree while it runs (only `--files` and
  `--all-files` do not), so run it only when nobody has uncommitted work there.
- **Push and let CI gate regression** — CI runs the Postgres parity suite on every
  PR; monitor the PR and fix failures there.
