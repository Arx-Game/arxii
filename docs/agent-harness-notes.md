# Agent harness notes

Dated workarounds for Claude Code and devcontainer behaviour, with the incidents
that produced them. **These are not project invariants.** CLAUDE.md keeps the
rule and a one-line pointer here; this file keeps the why and the evidence, so an
agent pays for the story only when it needs it. Each entry names the harness
behaviour it works around. When a harness release removes that behaviour, delete
the entry and the rule it justified.

Machine scope, used throughout: **the workstation** (TehomCD's, well above 8 GiB
visible to the container) and **the solo laptop** (16 GB host, 6 GB WSL VM,
4 GiB app container; `grep MemTotal /proc/meminfo` under 8 GiB). Rules that
exist to make parallel implementers safe apply on the workstation; on the laptop
there is one agent, sequential, and most of them never fire.

## Implementers sharing a worktree: the commit hook, not serialisation (#3814, ADR-0296)

Workstation only. pre-commit's own hook runs `git checkout -- .` over the whole
worktree while a commit's hooks run, so a sibling's uncommitted edits vanish for
about 50 seconds and anything it writes then can be lost; a failed auto-fix then
invites `git add -A`, which sweeps the sibling's files into the commit. The
installed hook (`tools/githooks/pre-commit`, via `just install-git-hooks`) checks
staged files without clearing anything. That is why up to three implementers may
share one worktree under CLAUDE.md's conditions (disjoint file lists, named
siblings, pathspec commits, `SKIP=ty,typescript`).

Why the index matters: a pathspec commit holds `index.lock` while its hooks run,
so a sibling's `git add` or commit in that window fails with "index.lock: File
exists". Wait and retry; never delete `index.lock`. `refs/stash` is shared by
every worktree, which is why `git stash` is banned in a wave. `tsc` alone reaches
about 1.3 GB on a 4 GiB container (#3707), which is why siblings skip `ty` and
`typescript` and the coordinator runs each once before pushing.
`check-type-annotations` stays on: it is the only annotation check (a no-op under
CI's `--all-files`), and a failure it raises on a sibling's staged file clears on
a rerun.

## Subagents that background a command die silently (#1909, #2698, #3652)

Background completion notifications re-invoke the main loop only, so a subagent
that backgrounds a command and ends its turn "waiting for the notification" never
wakes. Telling it not to failed across three sessions: 2 stalls in #1909, 6+ on
2026-07-06/07, 6 of 7 agents in #2698 despite a capitalised block naming
`run_in_background`, `&`, `Monitor` and poll-a-file by name.

**#3652 found the mechanism.** The Bash tool's default timeout is 120 seconds and
the harness auto-backgrounds anything that exceeds it. An agent running a long
suite in the foreground gets it backgrounded out from under it, then waits on a
notification that only ever wakes the main loop. It never chose to background
the command, so telling it not to cannot prevent this. Two of nine implementers
on that plan stalled this way; once dispatches carried an explicit `timeout`
(for example `600000`) on the long test call, the rest ran a 4.5-5 minute suite
to completion in the foreground with no stalls.

Why ordering is the control: in #2698 the agents dispatched before the "commit,
THEN test" line stranded 21, 68 and 72 uncommitted files when they stalled; the
ones dispatched after it stalled just the same but had already committed, so
recovery was reading `git log` and moving on. The stall was never the cost. The
unrecoverable work was. Recovery when it still matters: resume the agent with a
message ordering it to re-run the checks in the foreground and commit before
ending its turn.

## A subagent that skips the worktree anchor drifts into the main checkout (#2029)

An absolute worktree path in the prompt is not enough. A subagent that does not
`cd <worktree>` then `pwd` and `git status --short` as its first action drifts
into the shared main checkout, where concurrent sessions clobber its uncommitted
work. Near-miss on #2029. Workstation only: on the laptop the branch lives in the
main checkout by design and there is no sibling to collide with.

## `cd && <command>` is flagged for manual approval on Windows (mid-2026)

Claude Code on a Windows host flags every `cd && <command>` for manual approval
as a bare-repo-attack mitigation, which blocks automation. Use `git -C /path`,
absolute paths, or a tool's own directory flag. Inside the devcontainer no
permission prompts fire at all, so this is host-only friction. Relax the rule if
a future release stops flagging the shape.

## A permission prompt stalls an overnight run, even in bypass mode (2026-11-15)

Claude Code still asks a person to approve a Bash command that works out its own
arguments while running (an array filled by `awk`, a `$(...)` substitution, a
loop over files), because it cannot rule out `rm`. Sonnet subagents wrote commit
commands like this to build the list of named files, and an unattended run sat at
the prompt for hours. A PermissionRequest hook now answers a Bash prompt in a
bypassPermissions or dontAsk session with "deny" and a rewrite hint, so the agent
retries (`tools/hooks/deny_permission_prompts.py`). It never touches other tools
(AskUserQuestion and ExitPlanMode go through the same dialog) or sessions in other
modes, and `ARXII_ALLOW_PROMPTS=1` turns it off. `.devcontainer/post-create.sh`
runs `tools/hooks/install.py`, which copies the script into the Claude config
directory and registers the copy, so the hook never depends on what the main
checkout has checked out. The copy only refreshes when the installer runs, so
re-run `python3 tools/hooks/install.py` after changing the hook. Because the owner
runs every session in bypass mode, a watched session is denied too unless
`ARXII_ALLOW_PROMPTS=1` is set before `claude` starts.

A first draft (PR #5132, before review) would have bricked the container in two
ways. It registered the hook for every tool and in every container session, which
denied AskUserQuestion, plan-mode exits and every prompt in a watched session. It
also added a PreToolUse hook that ran a script from the main checkout, and a
PreToolUse command that cannot open its script exits 2, which blocks the tool:
with the main checkout on a branch without the script, every Bash call in every
session would have failed. Keep any hook registered here on PermissionRequest (a
failing PermissionRequest hook leaves the prompt as it was), and run it from a copy
in the config directory.

The older hooks in the gitignored `.claude/hooks/` were never registered in the
devcontainer and do not run there.

## Batched mutating tool calls cascade-cancel

When one call in a parallel batch errors or hits an approval prompt, the harness
cancels every sibling in that batch, and most of the intended work silently does
not run. This is why repo-mutating operations go one per message; read-only
fan-out can still be batched.

## `arx start` killed other worktrees' test runs (#5240)

On 2026-11-21 nine builders worked in parallel worktrees and one builder's `arx start`
printed "Killed 2 stale process(es)" twice with nothing listening on 4001 or 4002: the
dead processes were other builders' `arx test` runs, which ended with no result and were
read as test failures. The cleanup matched every Python process whose command line named
`evennia`, `twistd`, `server.py` or `portal.py`, so a test run and a neighbour's server
looked the same as this checkout's stale server. It now kills only the server and portal
of its own checkout (working directory or launched interpreter path inside the checkout
root, a worktree nested under the main checkout counting as its own checkout) and prints
what it left alone. `arx stop --hard` and `evennia stop` (`just stop`) still act on every
checkout.

## Retired

- **`workflow-friction-audit` skill (2026-09-25).** Designed 2026-05-26
  (`docs/architecture/skill-friction-audit-and-takeaways-design.md`) to log
  recurring tool failures for a periodic audit. In four months the log never
  received an entry: agents do not volunteer to log friction mid-task, and the
  permission-prompt trigger it replaced does not exist inside the container.
  Friction now goes into this file directly, or into a memory note, at the moment
  it is fixed.

## Agent prose makes the owner read it twice (2026-11-28)

Issue and PR titles listed every change in one long sentence, and summaries ended
sentences with a clause that only made sense after rereading the one before it
("Review's Age and Birthday rows open Appearance, where both are asked"). They also
described a change in the present tense alone, so the owner could not tell whether
a sentence described the bug or the fix (PR #5332). Sending every reply to the
`plain-prose-reviewer` agent cost about two minutes and a Haiku run each time.
`tools/hooks/prose_complexity.py` now scores sentences by structure (clauses joined
by commas, a trailing clause that points back with "both" or "either", a title that
lists three or more things) in under a second. Chat replies are piped through it, and
the reviewer runs it first. A second hook from `tools/hooks/install.py`,
`prose_check.py` (PreToolUse on Bash), runs it on every `gh issue`/`gh pr` create,
edit or comment and shows the list as advice. It never blocks: the owner ruled that
length and structure are smells, not the test, because clipped prose is as hard to
read as dense prose. The hook imports the scorer from a copy installed beside it, and
any failure exits 0, so it cannot block a command the way the first PreToolUse draft
of #5132 did.

**2026-12-02: a Fable session wrote the same habits.** The rules told a Fable-family
session to skip the `plain-prose-reviewer`. A Fable session then posted #4458 with the
title "Thread perks: one catalog, bought with points a thread earns" and showed the
owner a demo. He called the title "extremely noticeable as AI-written, distractingly
so". The reviewer, run afterwards, found 38 lines of the same family on the demo and
61 in the spec, and the scorer had flagged none of the titles. He also flagged a
section headed "Yours": an agent feels compelled to address a user, and the screen's
real contrast was owned against not owned. Three things changed. The reviewer now runs
on text that lasts in every session. The scorer flags a comma followed by a participle
and a preposition wherever one appears in a sentence or a title. It also flags the
phrase "yours to". Three reviewers read demo and screen copy: `plain-prose-reviewer`,
`design-prereview-reviewer` and `overexplaining-copy-reviewer`. Each now flags text
that addresses the player where nobody else is on the screen. The plain-prose reviewer
rewrote terse screen copy into "You ..." sentences on that demo, and it no longer does.
The same demo tagged the player's own text "hers" beside tags that read "staff" and
"fixed". A possessive pronoun in place of a role name is the same habit, and the
reviewers flag it on any label, shown to players or not.
