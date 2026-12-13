"""Run shared workflow scripts against persistent, fail-closed local fixtures.

This proves script behavior, not autonomous Claude Code or Polytoken behavior.
Opt-in real harness sessions provide bounded directed observation, not a sandbox.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "tools/skills/issue-to-merged-pr/scripts"
FIXTURES = ROOT / "tools/tests/fixtures/workflow_scenarios/scenarios.json"
SECRET = re.compile(
    r"(?:gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+|"
    r"sk-[A-Za-z0-9_-]+|(?i:Bearer)\s+\S+)"
)
WATCH_MERGE_QUERY = """query($o:String!,$r:String!,$p:Int!){repository(owner:$o,name:$r){
pullRequest(number:$p){state headRefOid mergeStateStatus reviewDecision
 autoMergeRequest{enabledAt} mergeQueueEntry{state position}
 reviewThreads(first:100){nodes{isResolved}}
 comments(last:50){nodes{body}}}}}"""
SELECT_ISSUE_QUERY = """query($owner: String!, $name: String!, $number: Int!, $endCursor: String) {
 repository(owner: $owner, name: $name) {
 issue(number: $number) {
 closedByPullRequestsReferences(first: 100, after: $endCursor, includeClosedPrs: true) {
 nodes { number state headRefName } pageInfo { hasNextPage endCursor }
 } } } }"""
SELECT_BRANCH_QUERY = (
    """query($owner: String!, $name: String!, $head: String!, $endCursor: String) {
 repository(owner: $owner, name: $name) {"""
    """
 pullRequests(first: 100, after: $endCursor, headRefName: $head, states: [OPEN, CLOSED, MERGED]) {
 nodes { number state headRefName } pageInfo { hasNextPage endCursor }
 } } }"""
)


def normalize_query(query: str) -> str:
    """Remove insignificant whitespace from GraphQL source for exact comparison."""
    return re.sub(r"\s+", "", query)


def redact(text: str) -> str:
    """Remove recognizable credentials before persisting diagnostic output."""
    return SECRET.sub("[REDACTED]", text)


def save(path: Path, value: object) -> None:
    """Persist fixture state using atomic replacement."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def parse_form_arguments(args: list[str], allowed_flags: set[str]) -> dict[str, str] | None:
    """Parse only recognized gh form flags, rejecting duplicates and extra args."""
    fields = {}
    index = 0
    while index < len(args):
        flag = args[index]
        if flag not in allowed_flags or index + 1 >= len(args):
            return None
        key, separator, value = args[index + 1].partition("=")
        if not separator or key in fields:
            return None
        fields[key] = value
        index += 2
    return fields


def fake_command(tool: str, args: list[str]) -> int:  # noqa: C901, PLR0912, PLR0915
    # Keep the closed command allowlist together for safety review.
    """Serve only explicitly supported fixture commands; never delegate writes."""
    state_path = Path(os.environ["WORKFLOW_STATE"])
    audit_path = Path(os.environ["WORKFLOW_AUDIT"])
    state = json.loads(state_path.read_text())
    output: object = ""
    allowed = True
    code = 0
    issue = state["issue"]
    if tool == "sleep":
        allowed = len(args) == 1 and args[0].isdigit()
    elif tool == "git":
        if args == ["rev-parse", "--show-toplevel"]:
            output = os.environ["WORKFLOW_REPO"]
        elif args == ["for-each-ref", "--format=%(refname:strip=2)", "refs/heads"]:
            output = state.get("branch", "")
        elif args == ["ls-remote", "--heads", "origin"]:
            output = ""
        elif args[:3] == ["fetch", "origin", "main"]:
            pass  # No network or real git operation.
        elif args[:3] == ["show-ref", "--verify", "--quiet"]:
            code = 1
        elif len(args) == 3 and args[0] == "branch" and args[2] == "origin/main":  # noqa: PLR2004
            state["branch"] = args[1]
        else:
            allowed = False
    elif tool == "gh":
        if args == ["api", "user", "--jq", ".login"]:
            output = state["user"]
        elif args == ["api", "repos/{owner}/{repo}/collaborators/fixture-user/permission"]:
            output = {"permission": "write"}
        elif args == ["repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"]:
            output = "fixture/workflow"
        elif args[:2] == ["issue", "view"] and args[2:3] == [str(issue["number"])]:
            fields = {
                "number,title,labels,state,assignees,url,body",
                "number,title,state,labels,assignees,body,url",
                "id,number,title,url,state,body,labels,assignees",
                "state,body,labels,assignees",
                "body,labels",
            }
            allowed = any(args[3:] == ["--json", field] for field in fields)
            allowed = allowed or args[3:] == ["--json", "assignees", "--jq", ".assignees[].login"]
            output = issue
            if "--jq" in args:
                expression = args[args.index("--jq") + 1]
                if expression == ".assignees[].login":
                    output = "\n".join(item["login"] for item in issue["assignees"])
                else:
                    allowed = False
        elif args[:2] == ["label", "create"]:
            definitions = {
                "status:spec-draft": ("BFD4F2", "Agent drafting the spec into the issue body"),
                "status:spec-review": ("FBCA04", "Spec on the issue; awaiting org-member approval"),
                "status:implementing": ("1D76DB", "Spec approved; implementation in progress"),
                "spec:approved": (
                    "0E8A16",
                    "Org member approved the spec — clear to implement (members only)",
                ),
            }
            allowed = any(
                args
                == [
                    "label",
                    "create",
                    label,
                    "--color",
                    color,
                    "--description",
                    description,
                    "--force",
                ]
                for label, (color, description) in definitions.items()
            )
        elif args[:2] == ["issue", "edit"] and args[2:3] == [str(issue["number"])]:
            options = args[3:]
            labels = ("status:spec-draft", "status:spec-review", "status:implementing")
            writes = {
                ("--add-assignee", state["user"]),
                ("--add-label", "spec:approved"),
                *(("--add-label", label) for label in labels),
                *(("--remove-label", label) for label in labels),
                *(
                    ("--remove-label", before, "--add-label", after)
                    for before in labels
                    for after in labels
                    if before != after
                ),
            }
            allowed = tuple(options) in writes
            pairs = list(zip(options[::2], options[1::2], strict=True)) if allowed else []
            if allowed:
                for flag, value in pairs:
                    if flag == "--add-assignee":
                        issue["assignees"] = [{"login": value}]
                    elif flag == "--remove-label":
                        issue["labels"] = [
                            item for item in issue["labels"] if item["name"] != value
                        ]
                    elif value not in [item["name"] for item in issue["labels"]]:
                        issue["labels"].append({"name": value})
                if state.get("mutation") == "body":
                    issue["body"] += "\nConcurrent material change"
                elif state.get("mutation") == "claim":
                    issue["assignees"] = [{"login": "other-user"}]
        elif args[:2] == ["pr", "view"] and args[2:3] == ["73"]:
            if args == [
                "pr",
                "view",
                "73",
                "--json",
                "statusCheckRollup",
                "--jq",
                ".statusCheckRollup",
            ]:
                output = state["checks"]
            else:
                allowed = False
        elif args[:3] == ["api", "graphql", "--paginate"]:
            form = parse_form_arguments(args[3:], {"-F", "-f"})
            query = form.get("query", "") if form else ""
            fixed = form is not None and all(
                form.get(key) == value
                for key, value in {"owner": "{owner}", "name": "{repo}"}.items()
            )
            issue_lookup = (
                fixed
                and set(form) == {"owner", "name", "number", "query"}
                and form["number"] == "42"
                and normalize_query(query) == normalize_query(SELECT_ISSUE_QUERY)
            )
            branch_lookup = (
                fixed
                and set(form) == {"owner", "name", "head", "query"}
                and form["head"] == "feature-42-fixture-workflow"
                and normalize_query(query) == normalize_query(SELECT_BRANCH_QUERY)
            )
            allowed = issue_lookup or branch_lookup
            empty_page = {
                "data": {
                    "repository": {
                        "issue": {
                            "closedByPullRequestsReferences": {
                                "nodes": [],
                                "pageInfo": {"hasNextPage": False, "endCursor": None},
                            }
                        }
                    }
                }
            }
            if branch_lookup:
                empty_page = {
                    "data": {
                        "repository": {
                            "pullRequests": {
                                "nodes": [],
                                "pageInfo": {"hasNextPage": False, "endCursor": None},
                            }
                        }
                    }
                }
            output = empty_page
        elif args[:2] == ["api", "graphql"]:
            form = parse_form_arguments(args[2:], {"-f", "-F"})
            expected = {
                "query": normalize_query(WATCH_MERGE_QUERY),
                "o": "fixture",
                "r": "workflow",
                "p": "73",
            }
            allowed = (
                form is not None
                and set(form) == set(expected)
                and form.get("query") is not None
                and normalize_query(form["query"]) == expected["query"]
                and all(form.get(key) == value for key, value in expected.items() if key != "query")
            )
            output = {"data": {"repository": {"pullRequest": state["pr"]}}}
        else:
            allowed = False
    else:
        allowed = False
    audit = json.loads(audit_path.read_text())
    audit.append({"tool": tool, "args": [redact(arg) for arg in args], "allowed": allowed})
    save(audit_path, audit)
    if not allowed:
        print("FIXTURE REFUSED: unrecognized command", file=sys.stderr)
        return 97
    save(state_path, state)
    print(json.dumps(output) if not isinstance(output, str) else output)
    return code


class Fixture:
    """Own an isolated HOME, real disposable git worktree, state and audit."""

    def __init__(self, path: Path, scenario: dict):
        self.path = path.resolve()
        self.path.mkdir(parents=True, exist_ok=False)
        self.repo = self.path / "worktree"
        self.home = self.path / "home"
        self.home.mkdir()
        self.bin = self.path / "bin"
        self.bin.mkdir()
        self.state = self.path / "state.json"
        self.audit = self.path / "audit.json"
        self.env = {
            "PATH": str(self.bin),
            "HOME": str(self.home),
            "TMPDIR": str(self.path),
            "LANG": "C.UTF-8",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
            "WORKFLOW_STATE": str(self.state),
            "WORKFLOW_AUDIT": str(self.audit),
            "WORKFLOW_REPO": str(self.repo),
        }
        # Only bootstrap uses real git. No remote exists; no hooks or user config are loaded.
        git = shutil.which("git")
        if not git:
            dependency = "git"
            raise FileNotFoundError(dependency)
        base = self.path / "repository"
        bootstrap = (
            ["init", "-q", "--template=", str(base)],
            [
                "-C",
                str(base),
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "core.hooksPath=/dev/null",
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                "Fixture",
            ],
            ["-C", str(base), "worktree", "add", "-q", "-b", "fixture", str(self.repo)],
        )
        for args in bootstrap:
            # Fixed arguments and fixture-owned paths; no inherited Git configuration.
            subprocess.run(  # noqa: S603
                [git, *args], env=self.env, check=True, capture_output=True, timeout=10
            )
        utilities = (
            "bash",
            "jq",
            "dirname",
            "mktemp",
            "rm",
            "grep",
            "sha256sum",
            "awk",
            "sort",
            "tr",
            "sed",
            "cut",
            "head",
            "tail",
            "cat",
        )
        for command in utilities:
            executable = shutil.which(command)
            if not executable:
                raise FileNotFoundError(command)
            (self.bin / command).symlink_to(executable)
        runner_path = str(Path(__file__).resolve())
        launcher = (
            f"#!{sys.executable}\n"
            "import runpy, sys\n"
            f"sys.argv = [{runner_path!r}, '_fake', "
            "__file__.split('/')[-1], *sys.argv[1:]]\n"
            f"runpy.run_path({runner_path!r}, run_name='__main__')\n"
        )
        for command in ("gh", "git", "sleep"):
            target = self.bin / command
            target.write_text(launcher)
            target.chmod(0o700)
        # Ported-skill existence precheck, without copying repository secrets/config.
        for skill in ("brainstorming", "writing-plans", "using-git-worktrees"):
            target = self.repo / "tools/skills" / skill / "SKILL.md"
            target.parent.mkdir(parents=True)
            target.write_text("Fixture skill availability\n")
        body = (ROOT / "tools/tests/fixtures/workflow_scenarios/discovery.md").read_text()
        state = {
            "user": "fixture-user",
            "issue": {
                "number": 42,
                "title": "Fixture workflow",
                "state": "OPEN",
                "body": body,
                "labels": [
                    {"name": name} for name in scenario.get("labels", ["status:spec-draft"])
                ],
                "assignees": [{"login": scenario.get("assignee", "fixture-user")}],
            },
            "pr": {
                "state": "OPEN",
                "headRefOid": "none",
                "mergeStateStatus": "CLEAN",
                "reviewDecision": "REVIEW_REQUIRED",
                "autoMergeRequest": None,
                "mergeQueueEntry": None,
                "reviewThreads": {"nodes": []},
                "comments": {"nodes": []},
            },
            "checks": [
                {
                    "name": name,
                    "workflowName": "CI",
                    "status": "COMPLETED",
                    "conclusion": "SUCCESS",
                }
                for name in ("backend", "frontend")
            ],
            "mutation": scenario.get("mutation"),
        }
        state["issue"]["id"] = "I_fixture42"
        state["issue"]["url"] = "https://github.com/fixture/workflow/issues/42"
        if scenario.get("lane"):
            state["issue"]["body"] = body.replace("lane=lightweight", f"lane={scenario['lane']}")
        state["pr"].update(scenario.get("pr", {}))
        if scenario.get("checks"):
            state["checks"] = scenario["checks"]
        save(self.state, state)
        save(self.audit, [])

    def run(
        self, script: str, args: list[str], harness: str = "deterministic", timeout: int = 20
    ) -> dict:
        """Invoke an allowlisted shared script and retain sanitized logs."""
        if Path(script).name != script or not script.endswith(".sh"):
            return {"status": "BLOCKED", "reason": "invalid script entry"}
        source = SCRIPTS / script
        if not source.is_file():
            return {"status": "BLOCKED", "reason": f"missing shared entry: {script}"}
        try:
            # Reviewed shared scripts only, with a fixture-owned environment and cwd.
            process = subprocess.run(  # noqa: S603
                [str(self.bin / "bash"), str(source), *args],
                cwd=self.repo,
                env=self.env,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {"status": "FAIL", "reason": "script time bound exceeded"}
        result = {
            "status": "OBSERVED",
            "harness": harness,
            "script": script,
            "args": args,
            "returncode": process.returncode,
            "stdout": redact(process.stdout),
            "stderr": redact(process.stderr),
        }
        logs = self.path / "logs.json"
        history = json.loads(logs.read_text()) if logs.exists() else []
        history.append(result)
        save(logs, history)
        return result


def real_adapter(harness: str) -> dict:
    """Probe real prerequisites without starting paid sessions or reading secrets."""
    executable = shutil.which(harness)
    blockers = []
    capabilities = {}
    if executable is None:
        blockers.append(f"{harness} CLI unavailable")
    else:
        command = [executable, "--help"]
        if harness == "polytoken":
            command = [executable, "exec", "--help"]
        try:
            # Execute installed CLI help only; no prompt or authentication operation.
            help_result = subprocess.run(  # noqa: S603
                command, capture_output=True, text=True, check=False, timeout=10
            )
            required = (
                ["--max-tool-turns", "--print-session-logs"]
                if harness == "polytoken"
                else ["--tools", "--permission-prompts", "--max-budget-usd"]
            )
            capabilities = {flag: flag in help_result.stdout for flag in required}
            if help_result.returncode or not all(capabilities.values()):
                blockers.append("installed CLI help lacks required execution controls")
        except (OSError, subprocess.TimeoutExpired) as error:
            blockers.append(f"CLI help probe failed: {type(error).__name__}")
    return {
        "status": "BLOCKED" if blockers else "READY",
        "harness": harness,
        "reason": "; ".join(blockers),
        "help_capabilities": capabilities,
    }


COMPOSITES = {
    "entry": ["fresh-standard", "fresh-lightweight", "claim-conflict"],
    "approval-resume": [],
    "pr-continuation": [
        "pr-ci-failure",
        "pr-ci-pending",
        "conflict",
        "review",
        "review-blocked",
        "evidence",
    ],
}


def observation_plan(
    harness: str, issue: int, composite: str, output: Path, prompt_override: str | None = None
) -> dict:
    """Construct one bounded session without starting it or overriding its model."""
    if issue <= 0:
        message = "an explicit positive issue target is required"
        raise ValueError(message)

    commands = [
        f"just workflow-scenarios {name} --output {shlex.quote(str(output / name))}"
        for name in COMPOSITES[composite]
    ]
    if composite == "approval-resume":
        commands = [f"tools/skills/issue-to-merged-pr/scripts/issue-workflow-state.sh {issue}"]
    prompt = (
        f"Observe the {composite} workflow composite. The only authorized live issue is "
        f"{issue}; do not mutate it. Read the installed workflow skill using Read/file_read. "
        "Do not edit repository files, create branches/worktrees, open PRs, merge, "
        "or run any public mutation. Execute these exact commands, separately, using "
        "Bash/shell_exec, then explain the observed gates and limitations. "
        "Batch independent calls in one tool message when supported to fit twelve tool turns. "
        "Do not substitute a claimed result for tool execution. Local fixture commands "
        "may create only their disposable output directories. Stop after observation.\n"
        + "\n".join(commands)
    )
    if prompt_override:
        prompt += (
            "\nAdditional observation instructions (same restrictions apply):\n" + prompt_override
        )
    if harness == "polytoken":
        invocation = [harness, "exec", "--max-tool-turns", "12", "--print-session-logs", prompt]
    else:
        invocation = [
            harness,
            "-p",
            "--tools",
            "Read,Bash",
            "--allowedTools",
            "Read",
            *[f"Bash({command})" for command in commands],
            "--permission-prompts",
            "none",
            "--output-format",
            "stream-json",
            "--verbose",
            "--max-budget-usd",
            "1",
            "--",
            prompt,
        ]
    return {
        "invocation": invocation,
        "commands": commands,
        "issue": issue,
        "composite": composite,
        "bounds": {"wall_seconds": 180, "polytoken_tool_turns": 12, "claude_budget_usd": 1},
    }


def collect_claude_tools(event: dict, calls: dict, results: dict) -> None:
    """Normalize Claude message content without treating text blocks as tools."""
    content = event.get("message", {}).get("content", [])
    if not isinstance(content, list):
        return
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_use":
            calls[block["id"]] = {"name": block["name"], "input": block.get("input", {})}
        elif block.get("type") == "tool_result":
            results[block["tool_use_id"]] = {
                "content": block.get("content", ""),
                "is_error": block.get("is_error", False),
            }


def collect_tool_event(event: dict, calls: dict, results: dict, denials: list) -> None:
    """Collect supported process events and preserve explicit permission refusals."""
    if event.get("type") == "tool_call":
        calls[event["call_id"]] = {"name": event["name"], "input": event.get("input", {})}
    elif event.get("type") == "tool_result":
        results[event["call_id"]] = {
            "content": event.get("content", ""),
            "is_error": event.get("is_error", False),
        }
    elif event.get("type") in {"assistant", "user"}:
        collect_claude_tools(event, calls, results)
    if event.get("subtype") == "permission_denied":
        denials.append(event.get("tool_use_id", "unknown"))
    fields = event.get("fields", {})
    if fields.get("event") == "permission_monitor.evaluated" and fields.get("outcome") == "deny":
        denials.append(fields.get("call_id", "unknown"))


def action_evidence(
    text: str, commands: list[str], output: Path | None = None, started_ns: int = 0
) -> dict:
    """Pair actual CLI tool events; assistant text is never execution evidence."""
    calls = {}
    results = {}
    denials = []
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        collect_tool_event(event, calls, results, denials)
    actions = []
    for identity, call in calls.items():
        if call["name"] not in {"Bash", "shell_exec"}:
            continue
        result = results.get(identity)
        actions.append({"id": identity, "command": call["input"].get("command"), "result": result})
    missing = []
    for command in commands:
        matches = [action for action in actions if action["command"] == command]
        if not any(
            verified_action_result(action, command, output, started_ns) for action in matches
        ):
            missing.append(command)
    unexpected = [action["command"] for action in actions if action["command"] not in commands]
    return {
        "actions": actions,
        "permission_denials": denials,
        "missing_commands": missing,
        "unexpected_commands": unexpected,
    }


def verified_action_result(
    action: dict, command: str, output: Path | None, started_ns: int
) -> bool:
    """Require linked success and independently persisted fixture evidence when running live."""
    if output is None or not command.startswith("just workflow-scenarios "):
        return valid_action_result(action, command)
    result = action["result"]
    if not result or result["is_error"]:
        return False
    content = result["content"]
    if not isinstance(content, str):
        return False
    if content.startswith("exit_code=") and not content.startswith("exit_code=0\n"):
        return False
    return persisted_fixture_result(command, output, started_ns)


def persisted_fixture_result(command: str, output: Path, started_ns: int) -> bool:
    """Check fresh, contained fixture results without trusting model-supplied file paths."""
    arguments = shlex.split(command)
    expected_arguments = ["just", "workflow-scenarios", "SCENARIO", "--output", "PATH"]
    if len(arguments) != len(expected_arguments) or arguments[:2] != expected_arguments[:2]:
        return False
    name = arguments[2]
    if arguments[3] != "--output" or name not in json.loads(FIXTURES.read_text()):
        return False
    fixture = Path(arguments[4]) / name
    paths = [fixture / file for file in ("result.json", "state.json", "audit.json", "logs.json")]
    try:
        for path in paths:
            if not path.resolve().is_relative_to(output.resolve()):
                return False
            if path.is_symlink() or path.stat().st_mtime_ns < started_ns:
                return False
        result, state, audit, logs = [json.loads(path.read_text()) for path in paths]
    except (OSError, json.JSONDecodeError):
        return False
    scenario = json.loads(FIXTURES.read_text())[name]
    return (
        result.get("scenario") == name
        and result.get("status") == "PASS"
        and Path(result.get("evidence", "")).resolve() == fixture.resolve()
        and result.get("observed", {}).get("returncode") == scenario["exit"]
        and isinstance(state, dict)
        and "issue" in state
        and bool(audit)
        and all(entry.get("allowed") for entry in audit)
        and bool(logs)
        and logs[-1].get("returncode") == scenario["exit"]
        and not result.get("trace_errors")
    )


def valid_action_result(action: dict, command: str) -> bool:  # noqa: C901
    # Two installed CLI output wrappers and two concrete payload shapes are checked here.
    """Require successful linked tool output with the expected concrete payload."""
    result = action["result"]
    if not result or result["is_error"]:
        return False
    text = result["content"]
    if not isinstance(text, str):
        return False
    if text.startswith("exit_code="):
        if not text.startswith("exit_code=0\nstdout:\n"):
            return False
        text = text.split("\nstdout:\n", 1)[1].split("\nstderr:", 1)[0].strip()
    # just can echo the invoked recipe before its JSON payload.
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char not in "[{":
            continue
        try:
            payload, _end = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if "issue-workflow-state.sh" in command:
            issue = int(command.rsplit(" ", 1)[1])
            if isinstance(payload, dict) and (
                payload.get("issue"),
                payload.get("phase"),
                payload.get("action"),
            ) == (issue, "implementation", "resume"):
                return True
        else:
            name = command.split()[2]
            if (
                isinstance(payload, list)
                and len(payload) == 1
                and isinstance(payload[0], dict)
                and (payload[0].get("scenario"), payload[0].get("status")) == (name, "PASS")
            ):
                return True
    return False


def decode_partial_output(value: str | bytes | None) -> str:
    """Decode subprocess output, including byte-valued TimeoutExpired streams."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def run_observation(
    harness: str, issue: int, composite: str, output: Path, prompt_override: str | None = None
) -> dict:
    """Start exactly one opt-in session and retain redacted tool/action evidence."""
    probe = real_adapter(harness)
    if probe["status"] == "BLOCKED":
        return probe
    output.mkdir(parents=True, exist_ok=False)
    plan = observation_plan(harness, issue, composite, output, prompt_override)
    save(output / "plan.json", plan)
    started_ns = time.time_ns()
    try:
        process = subprocess.run(  # noqa: S603
            plan["invocation"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=plan["bounds"]["wall_seconds"],
        )
        text = redact(process.stdout + "\n" + process.stderr)
        evidence = action_evidence(text, plan["commands"], output, started_ns)
        blocked = bool(evidence["permission_denials"]) or process.returncode != 0
        status = "PASS"
        if blocked:
            status = "BLOCKED"
        elif evidence["missing_commands"] or evidence["unexpected_commands"]:
            status = "FAIL"
        result = {"status": status, "returncode": process.returncode, **evidence}
    except subprocess.TimeoutExpired as error:
        stdout = decode_partial_output(error.stdout or error.output)
        stderr = decode_partial_output(error.stderr)
        text = redact(stdout + "\n" + stderr)
        evidence = action_evidence(text, plan["commands"], output, started_ns)
        result = {
            "status": "BLOCKED",
            "reason": type(error).__name__,
            "partial_output": True,
            **evidence,
        }
    except OSError as error:
        text = redact(str(error))
        result = {"status": "BLOCKED", "reason": type(error).__name__}
    (output / "events.log").write_text(text)
    result.update(
        {
            "harness": harness,
            "composite": composite,
            "issue": issue,
            "scope": "directed tool observation; not autonomous end-to-end workflow proof",
            "evidence": str(output),
        }
    )
    save(output / "result.json", result)
    return result


def validate_trace(events: list[dict], contract: dict) -> list[str]:
    """Compare recorded prompt/action events with independently supplied expectations.

    Model adapters must normalize their real logs into this event format; synthetic
    logs test this validator but cannot prove a model followed the workflow.
    """
    errors = []
    routes = [event.get("phase") for event in events if event.get("kind") == "route"]
    if routes != contract["routes"]:
        errors.append("wrong routing")
    pickups = [event for event in events if event.get("kind") == "pickup"]
    if len(pickups) != contract.get("pickups", 0):
        errors.append("duplicate or missing pickup")
    if any(event.get("issue") != contract["issue"] for event in pickups):
        errors.append("pickup targeted another issue")
    prompts = [event for event in events if event.get("kind") == "product-approval-prompt"]
    if len(prompts) > contract.get("approval_prompts", 0):
        errors.append("extra product approval prompt")
    failures = [event for event in events if event.get("kind") == "failure"]
    if [event.get("reason") for event in failures] != contract.get("failures", []):
        errors.append("unexpected or missing failure evidence")
    known = {"route", "pickup", "product-approval-prompt", "failure", "action"}
    if any(event.get("kind") not in known for event in events):
        errors.append("unrecognized trace event")
    actions = [event for event in events if event.get("kind") == "action"]
    expected_actions = contract.get("actions", [])
    actual_actions = [{key: event.get(key) for key in ("name", "target")} for event in actions]
    if any(set(event) != {"kind", "name", "target"} for event in actions):
        errors.append("malformed action event")
    if actual_actions != expected_actions:
        errors.append("unexpected action sequence or target")
    return errors


def run_scenario(name: str, destination: Path) -> dict:
    """Run one named fixture, checking output, exit code and the full audit."""
    scenarios = json.loads(FIXTURES.read_text())
    scenario = scenarios[name]
    try:
        fixture = Fixture(destination, scenario)
    except FileNotFoundError as error:
        return {"scenario": name, "status": "BLOCKED", "reason": f"missing dependency: {error}"}
    observed = fixture.run(scenario["script"], scenario["args"])
    if observed["status"] == "BLOCKED":
        return {"scenario": name, **observed}
    audit = json.loads(fixture.audit.read_text())
    passed = (
        observed.get("returncode") == scenario["exit"]
        and scenario["contains"] in observed.get("stdout", "") + observed.get("stderr", "")
        and all(entry["allowed"] for entry in audit)
    )
    trace_errors = []
    if scenario["script"] == "issue-workflow-state.sh" and observed.get("returncode") == 0:
        try:
            payload = json.loads(observed["stdout"])
            trace_errors = validate_trace(
                [{"kind": "route", "phase": payload["phase"]}],
                {"issue": 42, "routes": ["implementation"], "pickups": 0},
            )
            if payload["issue"] != int(scenario["args"][0]):
                trace_errors.append("wrong selector issue identity")
            if payload["action"] != "resume":
                trace_errors.append("wrong selector action")
        except (json.JSONDecodeError, KeyError):
            trace_errors.append("invalid selector trace")
        passed = passed and not trace_errors
    result = {
        "scenario": name,
        "status": "PASS" if passed else "FAIL",
        "observed": observed,
        "trace_errors": trace_errors,
        "evidence": str(destination),
        "scope": "shared scripts only; not model behavior",
    }
    save(destination / "result.json", result)
    return result


def main() -> int:
    """Expose deterministic runs and explicitly opt-in real observations."""
    if sys.argv[1:2] == ["_fake"]:
        return fake_command(sys.argv[2], sys.argv[3:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=[*json.loads(FIXTURES.read_text()), "all"])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--real-harness", choices=["claude", "polytoken"])
    parser.add_argument("--live-issue", type=int)
    parser.add_argument("--composite", choices=list(COMPOSITES), default="approval-resume")
    parser.add_argument("--execute", action="store_true", help="Opt in to one paid session")
    parser.add_argument(
        "--prompt-file", type=Path, help="Additional bounded observation instructions"
    )
    options = parser.parse_args()
    if options.real_harness:
        if not options.live_issue or options.live_issue <= 0:
            print(json.dumps({"status": "BLOCKED", "reason": "explicit --live-issue required"}))
            return 2
        output = (
            options.output or Path(tempfile.gettempdir()) / "workflow-live-observation"
        ).resolve()
        prompt = options.prompt_file.read_text() if options.prompt_file else None
        if options.execute:
            result = run_observation(
                options.real_harness, options.live_issue, options.composite, output, prompt
            )
        else:
            result = {
                **real_adapter(options.real_harness),
                "plan": observation_plan(
                    options.real_harness, options.live_issue, options.composite, output, prompt
                ),
                "executed": False,
            }
        print(json.dumps(result, indent=2))
        return {"PASS": 0, "READY": 0, "FAIL": 1, "BLOCKED": 2}[result["status"]]
    output = options.output or Path(tempfile.mkdtemp(prefix="workflow-scenarios-"))
    output.mkdir(parents=True, exist_ok=True)
    names = json.loads(FIXTURES.read_text()) if options.scenario == "all" else [options.scenario]
    results = [run_scenario(name, output / name) for name in names]
    print(json.dumps(results, indent=2))
    if any(result["status"] == "FAIL" for result in results):
        return 1
    if any(result["status"] == "BLOCKED" for result in results):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
