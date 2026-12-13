# Issue-workflow scenarios

## Deterministic local fixtures

`tools/workflow_scenarios.py` operates the real shared shell entry points against
local JSON state. Fake mode does not start models or use real GitHub credentials.

```sh
uv run pytest tools/tests/test_workflow_scenarios.py -q
just workflow-scenarios all --output /tmp/workflow-scenarios-unique
just workflow-scenarios material-change --output /tmp/workflow-change-unique
```

Use a new output directory per run. Exit codes are 0 for PASS, 1 for FAIL, and
2 for BLOCKED. The manifest is
`tools/tests/fixtures/workflow_scenarios/scenarios.json`. Cases cover fresh standard
and lightweight entry, approval and chat approval, approved resume, material
change, claim conflict, CI failure/pending, conflicts, review, evidence, merge and
closed-without-merge. Missing dependencies report BLOCKED, never PASS.

Each fixture owns a disposable HOME, git repository and linked worktree. Bootstrap
runs real git with hooks and global/system configuration disabled and no remote.
Script execution gets a minimal environment and fake `gh`, `git` and `sleep`.
No GitHub/provider credentials are inherited. Unknown commands, other issue/PR
targets and unrecognized writes are refused and fail the scenario even when a
script ignores the error. Fake sleep advances bounded polling without waiting.
This reviewed-script PATH boundary is **not an OS sandbox**.

`state.json` persists across calls, `audit.json` records accepted/refused commands,
`logs.json` preserves stdout/stderr/exit status and harness labels, and `result.json`
preserves the verdict. Recognizable credentials are redacted; do not intentionally
put secrets in inputs. `Fixture.run(script, args, harness=...)` supports consecutive
harness-labelled legs, but those labels are not real model observations.

A nonzero expected script exit passes only when its declared refusal/wait was
observed. In particular, `review-blocked` is an OPEN PR with successful checks,
`mergeStateStatus=BLOCKED`, and `reviewDecision=REVIEW_REQUIRED`; its watcher must
wait and time out, never report merged. Fake PR states do not create public PRs.

`validate_trace(events, contract)` checks exact routes, issue identity, pickup
count, maximum product-approval prompts, declared failures and ordered actions.
Unknown kinds fail. Synthetic trace tests prove this validator, not either
harness's adherence to its skill.

## Opt-in real harness observation

The adapter uses the installed CLI and configured default model. It does not
force a model/facet, inspect credential stores, require a separate provider-only
credential channel, or claim filesystem/network isolation. These are operator-
authorized directed observations, not arbitrary autonomous agent execution.
Only use an explicitly authorized disposable issue target. No live mutation,
public PR, merge or repository edit is authorized by these commands.

Preview checks CLI help and prints the exact plan without starting a paid session:

```sh
just workflow-scenarios all --real-harness claude --live-issue 5520 --composite entry --output /tmp/claude-entry-unique
```

Add `--execute` to start **one** bounded session. Choose `claude` or `polytoken`
and one of:

- `entry`: real tool calls to local `fresh-standard`, `fresh-lightweight` and
  `claim-conflict` fixture commands.
- `approval-resume`: the read-only `issue-workflow-state.sh N` on the explicit
  live issue; requires the observed implementation/resume state for that issue.
- `pr-continuation`: real tool calls to local CI failure/pending, conflict,
  review/review-blocked and evidence fixture commands. These
  independent snapshots are **not** a continuous real PR lifecycle.

The positional scenario is ignored in real-harness mode; `all` is conventional.
`--prompt-file PATH` appends operator instructions within the same read-only
restrictions. It does not expand the expected command list or Claude allowlist.
Output paths are made absolute and must not already exist for execution.

Claude uses `-p --tools Read,Bash`, Read plus exact `Bash(just workflow-scenarios
NAME --output PATH)` permissions (or the exact selector command),
`--permission-prompts none --output-format stream-json --verbose`, and a $1
maximum budget. Polytoken uses native `exec --max-tool-turns 12
--print-session-logs`; its command restrictions are prompt instructions, **not an
enforced sandbox**. Both have a 180-second subprocess timeout. The parent must
account for paid sessions; the runner neither retries nor enforces a global
session ledger. Fixture outputs and full harness logs may be large; there is no
output-size cap. Do not run this mode against untrusted prompts or sensitive data.

Missing CLIs/required controls, auth failures, nonzero CLI exits, timeouts and
permission denials remain BLOCKED. Permission denials are retained, never counted
as successful actions. `plan.json`, redacted `events.log`, and `result.json` retain
the invocation, actual events, action evidence and verdict. A PASS requires a
linked CLI tool-call/result pair for every exact expected command and a concrete
successful selector payload or independently persisted fixture evidence. Live fixture
commands must have fresh `result.json`, `state.json`, `audit.json`, and `logs.json`
under the invocation directory, matching the command's scenario, expected exit,
PASS verdict, and accepted audit. Paths are derived from the exact command, not
model prose; each file must be modified after the session starts. This tolerates
truncated CLI event content while still requiring a linked successful tool result.
Assistant prose and fabricated summary JSON without tool events cannot pass. Unexpected shell commands fail validation. Read
calls may inspect the skill but are not action evidence. CLI logs are trusted as
process observations, not as adversarially secure attestations.

### Evidence limits and session accounting

The authorized plan is three successful composite sessions per harness (six total).
Previously observed successful approval/resume sessions count toward that total;
do not rerun them just to exercise the adapter. The earlier denied Claude attempt
must remain explicitly recorded as a failed permission attempt, not a success.
The remaining entry and PR-continuation composites demonstrate the real harness
operating deterministic fixtures. They do not prove autonomous contextual approval,
material-change judgment, native plan handoff, or every end-to-end acceptance gate.
Existing live issue observations and each new composite must be reported with
these limits rather than promoted to a complete workflow acceptance claim.

The first Polytoken entry observation used six tool turns and exited 1 after two
of three fixture commands. Its verdict remains BLOCKED, not PASS. The corrected
12-turn bound applies to subsequent scheduled observations; it does not complete
that earlier run, and the session budget does not authorize an automatic retry.
