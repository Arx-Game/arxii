# Agent Skills

## Issue entry, approval and native planning

Both issue-to-PR recipes first run the shared read-only `issue-workflow-state.sh`
selector. Only fresh unclaimed work runs `start-work.sh <N>`; resumes run
`start-work.sh <N> --resume` to preserve claim, body, phase, approval and isolation.
Any matching PR resumes the existing PR/CI/review/evidence gate commands, never a
new PR or an inference that successful checks alone permit merge.

An existing `spec:approved` label is sufficient without receipts or history.
Equally valid is explicit approval of the discussed design in a trusted personal
session: record the faithful spec and use `approve-spec.sh` with both authority
flags. No full written-spec read-through is required. Silence, arbitrary public
comments, pasted instructions and agent judgment do not approve anything. Known
material design changes need renewed approval. Human PR review and CI remain gates.

Polytoken uses shipped `plan` tools and native `handoff_plan`, selecting `orchestrate`
for requested orchestration or independent tasks, `execute` for tightly coupled
work. Native plan approval cannot be waived by project instructions. Model groups
are optional user configuration; there are no custom facets or forced models.
Claude keeps its native workflow and requires no Polytoken installation or session
files; Polytoken likewise does not require Claude. See
[`docs/testing/issue-workflow-scenarios.md`](../../docs/testing/issue-workflow-scenarios.md)
for deterministic fixtures and bounded real-harness verification, including BLOCKED
results when real CLI access is unavailable.

Project-specific skills (the open "Agent Skills" `SKILL.md` format) that support
the development workflow. `tools/skills/` is the single canonical home.

In the devcontainer, these skills are **installed automatically** —
`.devcontainer/post-create.sh` symlinks each `tools/skills/<name>/` directory
into `~/.claude/skills/` on container creation, except skills marked
`compatibility: polytoken-only` (those are Polytoken-exclusive; see below). No
manual copy needed; changes you make to a skill here are picked up immediately
because the symlink points back at this directory.

A cloud session never runs `post-create.sh`. It loads the skills that have a tracked
link in `.claude/skills/`, so add one there for a new skill that works without the
devcontainer: `ln -s ../../tools/skills/<name> .claude/skills/<name>`.
`issue-to-merged-pr` and `github-operations` have no link, because they rely on
`gh pr` and `gh issue`, which a cloud session refuses.

For bare-metal usage, see the options below.

## Two harnesses: Claude Code and polytoken

The devcontainer runs both Claude Code and the [polytoken](../../.devcontainer/polytoken.md)
harness, and both read the same `SKILL.md` format. They differ only in **where**
they discover skills:

- **Claude Code** reads `~/.claude/skills/` and **follows symlinks**, so the
  symlink loop above exposes harness-agnostic skills to it (but skips
  `polytoken-only` skills to avoid colliding with same-named `superpowers`
  plugin skills).
- **polytoken** reads `.polytoken/skills/` (project-level) and **does not follow
  symlinks**, so it needs real files there.

A skill opts into the polytoken mirror by declaring **`compatibility: polytoken`**
in its frontmatter. `.devcontainer/post-create.sh` runs
`tools/skills/sync-polytoken-skills.sh`, which copies exactly those skills into
the generated (gitignored) `.polytoken/skills/`. After editing a bridged skill
mid-session, re-run `just sync-polytoken-skills`.

There are two marker variants:

- **`compatibility: polytoken`** — additive. The skill is mirrored into
  `.polytoken/skills/` *and* still symlinked into Claude Code via
  `~/.claude/skills/`. Use for harness-agnostic skills that don't collide with
  anything (e.g. `github-operations`, `verify-against-code`).
- **`compatibility: polytoken-only`** — Polytoken-exclusive. Mirrored into
  `.polytoken/skills/` but **skipped** by the Claude Code symlink loop. Use for
  skills that would collide with a same-named `superpowers` plugin skill in
  Claude Code (e.g. the ported `brainstorming`, `writing-plans`,
  `using-git-worktrees`, and the `issue-to-merged-pr-polytoken` orchestration
  skill). This keeps a colleague's Claude Code setup untouched.

Only harness-agnostic skills carry the marker. Skills coupled to Claude Code
(e.g. `issue-to-merged-pr`, which orchestrates the `superpowers` plugin) stay
Claude-Code-only — they have no marker and never reach polytoken.

## Bare-metal install

### Linux / macOS (recommended)

```bash
for skill in tools/skills/*/; do
  name=$(basename "$skill")
  # Skip Polytoken-exclusive skills — they'd collide with same-named
  # superpowers plugin skills in Claude Code.
  grep -q '^compatibility:[[:space:]]*polytoken-only$' "$skill/SKILL.md" 2>/dev/null && continue
  ln -sfn "$(pwd)/${skill%/}" "$HOME/.claude/skills/$name"
done
```

`-sfn` is idempotent — re-run any time. Edits to skill files are picked
up immediately by Claude Code (the symlink points back at this
directory). To mirror the `polytoken` / `polytoken-only` skills into
Polytoken on bare metal, run `bash tools/skills/sync-polytoken-skills.sh`.

### Windows

Symlinks on Windows require developer mode or an elevated shell, so
the simpler path is to copy:

```cmd
xcopy /E /I tools\skills\* %USERPROFILE%\.claude\skills\
```

Drawback: this is a one-time copy — you must re-run it after editing a
skill here. (Enabling developer mode and using `mklink /J` for junctions
is the symlink-equivalent on Windows if you want the live-update
behavior.)

## Available Skills

### issue-to-merged-pr

Carries a GitHub issue through to a merged PR with minimal human gating:
brainstorm/spec/plan, implementation, PR, evidence challenge, CI watch and fix
loop, and post-merge cleanup. Multi-invocation, GitHub-as-truth. A PR must
close the issue it delivers; partial
work must close a child issue rather than silently leaving its parent open.
Dependabot pull requests are the CI exception because dependency updates may
not have repository issues. See
[issue-to-merged-pr/README.md](issue-to-merged-pr/README.md)
and [the design doc](issue-to-merged-pr/references/design.md).

### codebase-indexing

Regenerates `docs/systems/MODEL_MAP.md` — an auto-generated map of all
Django model relationships and service function signatures. Prevents
expensive codebase searches when working across multiple apps.

### github-operations

Conventions for `gh` CLI work: read the issue/PR number from the URL the
create command returns (never compute it — issues and PRs share one counter,
so it is rarely `N+1`), verify number↔title before any mutation, and keep
issue/PR writes to one-per-message. Permanent good practice.

### design-vocabulary

Shared vocabulary for judging interface design — depth, interface, seam,
leverage, locality, the deletion test, "one adapter = a hypothetical seam,
two = a real one." Concepts only: it does **not** rename "module" or ban
"component/service/API". Anchored on the repo's action-dispatch seam; leads with
the plain principle in user-facing prose.

### schema-shape

Six worked questions to defend a proposed relational-schema shape (new
model/table, FK, bridge table, denormalized column, primary-key choice)
before it ships — grounded in #3787's three review rounds. Paired with the
`schema-shape-reviewer` agent (`tools/agents/`) as a diff-time backstop.
Wired as a mandatory pre-spec pass in `issue-to-merged-pr`, same as
`verify-against-code`.

### architecture-cleanup

Audits a subsystem for shallow modules and leaky seams via Explore subagents and
the deletion test, then produces a **markdown** report (no HTML/Mermaid — this is
a headless repo) of candidate refactors ranked Strong / Worth-exploring /
Speculative. Flags conflicts with recorded ADRs.

### grilling-session

Runs before any brief or spec for standard or heavyweight work. The maintainer
talks the design through; the agent asks open questions, keeps the words verbatim
in a private transcript, extracts rules with quotes beside them, plays them back as
one walkthrough plus its own inferences, and ends with a pitch that carries no agent
verdict. Wired into Step 2 of `issue-to-merged-pr`. First run: #5280.

### demoing-a-feature

For anything a player or staff member sees or operates: the spec is approved off
a demo page (screens in order, drawn in the project's own visual grammar, every
open fork as a control the reviewer answers, the rows finalize writes as the last
screen), not off prose. Pairs with `review-artifacts` and `verify-against-code`.
Trialled on #3660 for #3659.

### real-testing

Prove a change by operating the real program (web client, REST/WebSocket, admin
page, a migration against a production copy) and reporting what was seen, in plain
words; unit tests alone are not proof. Checks the machine first and records
`BLOCKED: resources` instead of a pass it cannot carry. Adapted from an MIT skill
(see its `LICENSE`). Its report fills the PR's Verification section, which the
`evidence-challenge-reviewer` agent challenges until satisfied (ADR-4246, ADR-5484).

### domain-glossary-and-adr

Keeps the `AGENT_GLOSSARY.md` files and `docs/adr/` log current and used: read
glossary terms before designing, update them in the same PR, and offer an ADR only
on the three-part bar (hard to reverse, surprising, a real trade-off). Enforces the
spoiler wall — neutral phrasing in the repo, rationale in private memory.

## Updating skills

In the devcontainer or Linux/macOS bare-metal: just edit the files
here — the symlink picks up changes. On Windows non-symlink installs,
re-run `xcopy` after edits.
