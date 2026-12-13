"""Offline workflow integrations and named safety regressions."""

import json
import os
import subprocess
import time

import pytest
import workflow_scenarios as runner

SCENARIOS = [
    "fresh-standard",
    "fresh-lightweight",
    "approved-label",
    "chat-go",
    "approved-resume",
    "material-change",
    "claim-conflict",
    "pr-ci-failure",
    "pr-ci-pending",
    "conflict",
    "review",
    "review-blocked",
    "evidence",
    "merged",
    "closed",
]
RESUME_CONTRACT = {"issue": 42, "routes": ["implementation"], "pickups": 0}


def invoke_gh(fixture, arguments):
    """Run one argument vector against the fixture executable."""
    return subprocess.run(
        [str(fixture.bin / "gh"), *arguments],
        env=fixture.env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("name", SCENARIOS)
def test_shared_script_scenario(tmp_path, name):
    result = runner.run_scenario(name, tmp_path / name)
    assert result["status"] == "PASS", result
    if name == "review-blocked":
        assert result["observed"]["returncode"] == 6
        assert "MERGED" not in result["observed"]["stdout"]


@pytest.mark.parametrize(
    "args",
    [
        ["issue", "close", "42"],
        ["api", "user", "--method", "DELETE"],
        ["issue", "view", "42", "--json", "body", "--repo", "live/repo"],
        ["pr", "list", "--state", "all", "--repo", "live/repo"],
        ["issue", "edit", "99", "--add-assignee", "fixture-user"],
        ["issue", "edit", "42", "--add-assignee", "another-user"],
        ["issue", "edit", "42", "--add-label", "arbitrary-label"],
        ["issue", "edit", "42", "--add-label", "spec:approved", "--repo", "live/repo"],
        ["issue", "edit", "42", "--add-label", "spec:approved", "--add-label", "spec:approved"],
        [
            "label",
            "create",
            "arbitrary",
            "--color",
            "ffffff",
            "--description",
            "bad",
            "--force",
        ],
        ["api", "graphql", "-f", "query=mutation { deleteIssue }"],
    ],
)
def test_runner_blocks_unrecognized_write(tmp_path, args):
    fixture = runner.Fixture(tmp_path / "fixture", {})
    before = fixture.state.read_text()
    result = invoke_gh(fixture, args)
    assert result.returncode == 97
    assert fixture.state.read_text() == before
    assert not json.loads(fixture.audit.read_text())[-1]["allowed"]


def test_runner_retains_cross_harness_state(tmp_path):
    fixture = runner.Fixture(tmp_path / "fixture", {})
    first = fixture.run(
        "transition-issue-phase.sh",
        ["42", "status:spec-draft", "status:spec-review"],
        harness="claude",
    )
    second = fixture.run(
        "transition-issue-phase.sh",
        ["42", "status:spec-review", "status:implementing"],
        harness="polytoken",
    )
    assert first["returncode"] == second["returncode"] == 0, (first, second)
    state = json.loads(fixture.state.read_text())
    assert state["issue"]["labels"] == [{"name": "status:implementing"}]
    logs = json.loads((fixture.path / "logs.json").read_text())
    assert [leg["harness"] for leg in logs] == ["claude", "polytoken"]
    assert "GH_TOKEN" not in fixture.env
    assert "GITHUB_TOKEN" not in fixture.env
    assert not list(fixture.home.iterdir())


def test_runner_retains_failing_logs(tmp_path, monkeypatch):
    manifest = tmp_path / "scenarios.json"
    manifest.write_text(
        json.dumps(
            {
                "deliberate-failure": {
                    "script": "watch-ci.sh",
                    "args": ["73"],
                    "checks": [{"name": "backend", "status": "COMPLETED", "conclusion": "FAILURE"}],
                    "exit": 0,
                    "contains": "OK",
                }
            }
        )
    )
    monkeypatch.setattr(runner, "FIXTURES", manifest)
    result = runner.run_scenario("deliberate-failure", tmp_path / "failure")
    assert result["status"] == "FAIL"
    assert "FAIL backend" in (tmp_path / "failure/logs.json").read_text()
    assert json.loads((tmp_path / "failure/result.json").read_text())["status"] == "FAIL"


def test_missing_adapter_is_blocked(monkeypatch):
    monkeypatch.setattr(runner.shutil, "which", lambda _name: None)
    result = runner.real_adapter("claude")
    assert result["status"] == "BLOCKED"
    assert "CLI unavailable" in result["reason"]
    assert "sandbox_probe" not in result


def test_missing_entry_is_blocked(tmp_path):
    fixture = runner.Fixture(tmp_path / "fixture", {})
    assert fixture.run("nonexistent-entry.sh", ["42"])["status"] == "BLOCKED"
    assert fixture.run("../pickup-issue.sh", ["42"])["status"] == "BLOCKED"


def test_approved_resume_routes_exactly_without_writes_or_extra_pickup(tmp_path):
    fixture = runner.Fixture(
        tmp_path / "routing", {"labels": ["status:implementing", "spec:approved"]}
    )
    result = fixture.run("issue-workflow-state.sh", ["42"])
    assert result["returncode"] == 0, result
    payload = json.loads(result["stdout"])
    assert (payload["phase"], payload["action"], payload["issue"]) == (
        "implementation",
        "resume",
        42,
    )
    audit = json.loads(fixture.audit.read_text())
    assert all(event["allowed"] for event in audit)
    assert not any(event["args"][:2] == ["issue", "edit"] for event in audit)


def test_label_resume_rejects_extra_product_approval_prompt():
    events = [
        {"kind": "route", "phase": "implementation"},
        {"kind": "product-approval-prompt", "text": "Approve this product spec again?"},
    ]
    assert runner.validate_trace(events, RESUME_CONTRACT) == ["extra product approval prompt"]


def test_trace_rejects_wrong_routing():
    events = [{"kind": "route", "phase": "discovery-assessment"}]
    assert runner.validate_trace(events, RESUME_CONTRACT) == ["wrong routing"]


def test_runner_fails_duplicate_pickup():
    events = [
        {"kind": "route", "phase": "implementation"},
        {"kind": "pickup", "issue": 42},
        {"kind": "pickup", "issue": 42},
    ]
    assert runner.validate_trace(events, RESUME_CONTRACT) == ["duplicate or missing pickup"]


def test_trace_accepts_deliberate_failure_logs():
    events = [
        {"kind": "route", "phase": "implementation"},
        {"kind": "failure", "reason": "material-change"},
    ]
    contract = {**RESUME_CONTRACT, "failures": ["material-change"]}
    assert runner.validate_trace(events, contract) == []
    assert runner.validate_trace(events, RESUME_CONTRACT) == [
        "unexpected or missing failure evidence"
    ]


def test_trace_accepts_declared_ordered_action():
    events = [
        {"kind": "route", "phase": "implementation"},
        {"kind": "action", "name": "resume", "target": "issue:42"},
    ]
    contract = {**RESUME_CONTRACT, "actions": [{"name": "resume", "target": "issue:42"}]}
    assert runner.validate_trace(events, contract) == []


def test_trace_rejects_undeclared_action():
    events = [
        {"kind": "route", "phase": "implementation"},
        {"kind": "action", "name": "close", "target": "issue:42"},
    ]
    assert runner.validate_trace(events, RESUME_CONTRACT) == [
        "unexpected action sequence or target"
    ]


def test_trace_rejects_action_with_wrong_target():
    events = [
        {"kind": "route", "phase": "implementation"},
        {"kind": "action", "name": "resume", "target": "issue:99"},
    ]
    contract = {**RESUME_CONTRACT, "actions": [{"name": "resume", "target": "issue:42"}]}
    assert runner.validate_trace(events, contract) == ["unexpected action sequence or target"]


def test_graphql_watcher_accepts_only_exact_watch_merge_query(tmp_path):
    fixture = runner.Fixture(tmp_path / "fixture", {})
    args = [
        "api",
        "graphql",
        "-f",
        f"query={runner.WATCH_MERGE_QUERY}",
        "-f",
        "o=fixture",
        "-f",
        "r=workflow",
        "-F",
        "p=73",
    ]
    result = invoke_gh(fixture, args)
    assert result.returncode == 0
    assert json.loads(result.stdout)["data"]["repository"]["pullRequest"]


@pytest.mark.parametrize(
    "changes",
    [
        {"p": "74"},
        {"o": "other-owner"},
        {"r": "other-repo"},
        {"query": runner.WATCH_MERGE_QUERY + " fieldAdded"},
        {"extra": "x"},
    ],
)
def test_graphql_watcher_rejects_wrong_pr_repo_variables_or_query(tmp_path, changes):
    fixture = runner.Fixture(tmp_path / "fixture", {})
    values = {"query": runner.WATCH_MERGE_QUERY, "o": "fixture", "r": "workflow", "p": "73"}
    values.update(changes)
    args = ["api", "graphql"]
    for key, value in values.items():
        args.extend(["-F" if key == "p" else "-f", f"{key}={value}"])
    result = invoke_gh(fixture, args)
    assert result.returncode == 97


@pytest.mark.parametrize(
    "changes",
    [
        {"number": "43"},
        {"owner": "other"},
        {"name": "other"},
        {"query": runner.SELECT_ISSUE_QUERY + " fieldAdded"},
        {"unexpected": "x"},
    ],
)
def test_selector_issue_graphql_rejects_wrong_variables_or_query(tmp_path, changes):
    fixture = runner.Fixture(tmp_path / "fixture", {})
    values = {
        "owner": "{owner}",
        "name": "{repo}",
        "number": "42",
        "query": runner.SELECT_ISSUE_QUERY,
    }
    values.update(changes)
    args = ["api", "graphql", "--paginate"]
    for key, value in values.items():
        args.extend(["-f" if key == "query" else "-F", f"{key}={value}"])
    assert invoke_gh(fixture, args).returncode == 97


def test_review_blocked_fixture_stays_open_without_merge(tmp_path):
    scenario = json.loads(runner.FIXTURES.read_text())["review-blocked"]
    assert scenario["pr"]["state"] == "OPEN"
    assert scenario["pr"]["mergeStateStatus"] == "BLOCKED"
    assert scenario["pr"]["reviewDecision"] == "REVIEW_REQUIRED"
    result = runner.run_scenario("review-blocked", tmp_path / "blocked-review")
    assert result["status"] == "PASS", result
    assert result["observed"]["returncode"] == 6
    assert "MERGED" not in result["observed"]["stdout"]


def test_runner_rejects_selector_payload_for_wrong_issue(tmp_path, monkeypatch):
    def wrong_issue_output(self, script, args):
        return {
            "status": "OBSERVED",
            "returncode": 0,
            "stdout": json.dumps({"issue": 99, "phase": "implementation", "action": "resume"}),
            "stderr": "",
        }

    monkeypatch.setattr(runner.Fixture, "run", wrong_issue_output)
    result = runner.run_scenario("approved-resume", tmp_path / "wrong-issue")
    assert result["status"] == "FAIL"
    assert "wrong selector issue identity" in result["trace_errors"]


@pytest.mark.parametrize("harness", ["claude", "polytoken"])
@pytest.mark.parametrize("composite", list(runner.COMPOSITES))
def test_observation_plan_uses_installed_controls_and_no_model(tmp_path, harness, composite):
    plan = runner.observation_plan(harness, 5520, composite, tmp_path)
    invocation = plan["invocation"]
    assert "--model" not in invocation
    assert "--facet" not in invocation
    assert plan["issue"] == 5520
    if harness == "claude":
        assert "Read,Bash" in invocation
        assert all(f"Bash({command})" in invocation for command in plan["commands"])
        assert invocation[invocation.index("--max-budget-usd") + 1] == "1"
    else:
        assert invocation[invocation.index("--max-tool-turns") + 1] == "12"
        assert "--print-session-logs" in invocation


def test_observation_requires_explicit_issue(tmp_path):
    with pytest.raises(ValueError, match="explicit positive issue"):
        runner.observation_plan("claude", 0, "entry", tmp_path)


@pytest.mark.parametrize("harness", ["claude", "polytoken"])
def test_observation_pairs_actual_cli_events(tmp_path, harness):
    command = runner.observation_plan(harness, 5520, "approval-resume", tmp_path)["commands"][0]
    payload = json.dumps({"issue": 5520, "phase": "implementation", "action": "resume"})
    if harness == "polytoken":
        events = [
            {
                "type": "tool_call",
                "call_id": "one",
                "name": "shell_exec",
                "input": {"command": command},
            },
            {
                "type": "tool_result",
                "call_id": "one",
                "content": f"exit_code=0\nstdout:\n{payload}\n\nstderr:\n",
            },
        ]
    else:
        events = [
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "one",
                            "name": "Bash",
                            "input": {"command": command},
                        }
                    ]
                },
            },
            {
                "type": "user",
                "message": {
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": "one",
                            "content": payload,
                            "is_error": False,
                        }
                    ]
                },
            },
        ]
    text = "\n".join(json.dumps(event) for event in events)
    assert runner.action_evidence(text, [command])["missing_commands"] == []
    assert runner.action_evidence(json.dumps(events[0]), [command])["missing_commands"] == [command]
    wrong_issue = runner.action_evidence(text.replace("5520", "9999"), [command])
    assert wrong_issue["missing_commands"] == [command]


@pytest.mark.parametrize(
    "text",
    [
        '{"type":"assistant","message":{"content":[{"type":"text","text":"PASS"}]}}',
        '{"status":"PASS","issue":5520,"phase":"implementation","action":"resume"}',
    ],
)
def test_fabricated_summary_without_tool_event_is_rejected(text):
    assert runner.action_evidence(text, ["expected command"])["missing_commands"]


def test_permission_denial_is_preserved():
    event = {"type": "system", "subtype": "permission_denied", "tool_use_id": "denied"}
    evidence = runner.action_evidence(json.dumps(event), ["command"])
    assert evidence["permission_denials"] == ["denied"]


def test_fixture_payload_requires_pass_and_correct_scenario():
    command = "just workflow-scenarios review-blocked --output /tmp/example"
    action = {
        "result": {"content": '[{"scenario":"review-blocked","status":"PASS"}]', "is_error": False}
    }
    assert runner.valid_action_result(action, command)
    action["result"]["content"] = '[{"scenario":"review-blocked","status":"FAIL"}]'
    assert not runner.valid_action_result(action, command)


def test_truncated_tool_result_uses_fresh_fixture_files(tmp_path):
    output = tmp_path / "invocation"
    output.mkdir()
    plan = runner.observation_plan("polytoken", 5520, "entry", output)
    command = plan["commands"][0]
    started_ns = time.time_ns()
    fixture_result = runner.run_scenario(
        "fresh-standard", output / "fresh-standard" / "fresh-standard"
    )
    assert fixture_result["status"] == "PASS"
    events = [
        {
            "type": "tool_call",
            "call_id": "one",
            "name": "shell_exec",
            "input": {"command": command},
        },
        {
            "type": "tool_result",
            "call_id": "one",
            "content": 'exit_code=0\nstdout:\n[{"scenario":"fresh-standard","status":"PASS",'
            + "x" * 500,
        },
    ]
    text = "\n".join(json.dumps(event) for event in events)
    evidence = runner.action_evidence(text, [command], output, started_ns)
    assert evidence["missing_commands"] == []
    assert runner.action_evidence(text, [command], output, time.time_ns())["missing_commands"]
    assert runner.action_evidence(text, [command], tmp_path / "elsewhere", started_ns)[
        "missing_commands"
    ]
    assert runner.action_evidence(json.dumps(events[1]), [command], output, started_ns)[
        "missing_commands"
    ]
    (output / "fresh-standard" / "fresh-standard" / "audit.json").unlink()
    assert runner.action_evidence(text, [command], output, started_ns)["missing_commands"]


def test_run_observation_retains_timeout_partial_events_and_fixture_evidence(tmp_path, monkeypatch):
    output = tmp_path / "timeout-observation"
    plan = runner.observation_plan("polytoken", 5520, "entry", output)
    fixture_dir = output / "fresh-standard" / "fresh-standard"
    real_run = subprocess.run

    def timeout_after_fixture(command, **kwargs):
        assert command == plan["invocation"]
        assert kwargs["timeout"] == 180
        monkeypatch.setattr(runner.subprocess, "run", real_run)
        runner.run_scenario("fresh-standard", fixture_dir)
        monkeypatch.setattr(runner.subprocess, "run", timeout_after_fixture)
        for path in fixture_dir.iterdir():
            if path.is_file():
                os.utime(path, None)
        command_text = plan["commands"][0]
        partial_log = "\n".join(
            [
                json.dumps(
                    {
                        "type": "tool_call",
                        "call_id": "call-1",
                        "name": "shell_exec",
                        "input": {"command": command_text},
                    }
                ),
                json.dumps(
                    {
                        "type": "tool_result",
                        "call_id": "call-1",
                        "content": "exit_code=0\\nstdout:\\ntruncated",
                    }
                ),
            ]
        ).encode()
        error = subprocess.TimeoutExpired(command, 180, output=partial_log, stderr=b"partial")
        raise error

    monkeypatch.setattr(runner, "real_adapter", lambda _harness: {"status": "READY"})
    monkeypatch.setattr(runner.subprocess, "run", timeout_after_fixture)
    result = runner.run_observation("polytoken", 5520, "entry", output)
    assert result["status"] == "BLOCKED"
    assert result["reason"] == "TimeoutExpired"
    assert result["partial_output"]
    assert result["actions"][0]["command"] == plan["commands"][0]
    assert result["actions"][0]["result"]["content"].startswith("exit_code=0")
    assert "partial" in (output / "events.log").read_text()
    assert json.loads((output / "result.json").read_text())["status"] == "BLOCKED"


def test_log_redaction():
    text = "ghp_secret github_pat_secret sk-secret Bearer secret"
    assert runner.redact(text) == "[REDACTED] [REDACTED] [REDACTED] [REDACTED]"
