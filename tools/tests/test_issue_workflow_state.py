"""Exercise issue selection and resumption with real Git and a local GitHub stub."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "tools/skills/issue-to-merged-pr/scripts"
BODY = """## Discovery assessment
- Outcome: resume safely.
- Success signal: no workflow state is overwritten.
- Stakeholder provenance: maintainer request.
- Impact: reversible tooling change.
- Lane rationale: bounded workflow change.
<!-- discovery:lane=standard;state=complete -->
<!-- spec:start -->
Approved spec.
<!-- spec:end -->
"""
GH_STUB = r"""#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys

args = sys.argv[1:]
state = Path(os.environ["WORKFLOW_STATE"])
log = Path(os.environ["WORKFLOW_LOG"])
with log.open("a") as stream:
    stream.write(json.dumps(args) + "\n")
payload = json.loads(state.read_text())
if args[:2] == ["api", "user"]:
    print("test-user")
elif args[:2] == ["issue", "view"]:
    if (
        os.environ.get("CLOSE_BEFORE_CLAIM")
        and args[args.index("--json") + 1] == "number,title,state,body,labels,assignees"
    ):
        payload["state"] = "CLOSED"
        state.write_text(json.dumps(payload))
    if "--jq" in args:
        print("\n".join(item["login"] for item in payload["assignees"]))
    else:
        print(json.dumps(payload))
elif args[:2] == ["api", "graphql"]:
    assert "--paginate" in args and "--slurp" not in args, args
    fields = dict(args[index + 1].split("=", 1)
                  for index, arg in enumerate(args) if arg in ("-F", "-f"))
    query = fields["query"]
    assert fields["owner"] == "{owner}" and fields["name"] == "{repo}", args
    assert "$endCursor: String" in query and "after: $endCursor" in query, query
    assert "pageInfo { hasNextPage endCursor }" in query, query
    assert "closingIssuesReferences" not in query, query
    if os.environ.get("PR_LOOKUP_FAIL"):
        sys.exit(1)
    prs = json.loads(os.environ.get("WORKFLOW_PRS", "[]"))
    if "closedByPullRequestsReferences" in query:
        assert fields["number"] == "42", fields
        assert "includeClosedPrs: true" in query, query
        prs = [pr for pr in prs if any(ref["number"] == 42
               for ref in pr.get("closingIssuesReferences", []))]
        key = "closedByPullRequestsReferences"
        override = "ISSUE_PR_PAGES"
    else:
        assert "headRefName: $head" in query, query
        assert "states: [OPEN, CLOSED, MERGED]" in query, query
        assert fields["head"] == "feature-42-existing" or fields["head"].startswith((
            "feature-42-", "fix-42-"
        )), fields
        prs = [pr for pr in prs if pr["headRefName"] == fields["head"]]
        key = "pullRequests"
        override = "HEAD_PR_PAGES"
    if override in os.environ:
        pages = json.loads(os.environ[override])
    else:
        pages = [{"nodes": prs, "pageInfo": {"hasNextPage": False, "endCursor": None}}]
    responses = []
    for page in pages:
        result = {key: page}
        if key == "closedByPullRequestsReferences":
            result = {"issue": result}
        responses.append({"data": {"repository": result}})
    for response in responses:
        print(json.dumps(response))
elif args[:2] == ["issue", "edit"]:
    if "--add-assignee" in args:
        if os.environ.get("CLAIM_NOOP"):
            pass
        elif os.environ.get("CLAIM_RACE"):
            payload["assignees"] = [{"login": "other-user"}]
        else:
            payload["assignees"] = [{"login": "test-user"}]
    if os.environ.get("CLAIM_SHARED"):
        payload["assignees"] = [{"login": "test-user"}, {"login": "other-user"}]
    if os.environ.get("CLAIM_BODY_RACE"):
        payload["body"] += "\nConcurrent edit"
        payload["labels"].append({"name": "status:spec-draft"})
    if "--remove-label" in args:
        label = args[args.index("--remove-label") + 1]
        payload["labels"] = [item for item in payload["labels"] if item["name"] != label]
    if "--add-label" in args:
        payload["labels"].append({"name": args[args.index("--add-label") + 1]})
    state.write_text(json.dumps(payload))
elif args[:2] != ["label", "create"]:
    print("Unexpected gh call: " + repr(args), file=sys.stderr)
    sys.exit(1)
"""


@pytest.fixture
def workflow(tmp_path):
    git_env = os.environ.copy()
    local_git_vars = subprocess.run(
        ["git", "rev-parse", "--local-env-vars"],
        check=True,
        capture_output=True,
        text=True,
        env=git_env,
    ).stdout.splitlines()
    for name in local_git_vars:
        git_env.pop(name, None)

    repo = tmp_path / "repo"
    repo.mkdir()
    remote = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "--bare", str(remote)],
        check=True,
        capture_output=True,
        env=git_env,
    )
    subprocess.run(
        ["git", "init", "-b", "main", str(repo)],
        check=True,
        capture_output=True,
        env=git_env,
    )

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            text=True,
            env=git_env,
        )

    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test User")
    (repo / ".gitignore").write_text(".claude/\n")
    for name in ("brainstorming", "writing-plans", "using-git-worktrees"):
        path = repo / "tools/skills" / name / "SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text("Available test skill.\n")
    git("add", ".")
    git("commit", "-m", "Initial test state")
    git("remote", "add", "origin", str(remote))
    git("push", "-u", "origin", "main")
    state = tmp_path / "state.json"
    log = tmp_path / "gh.log"
    stub = tmp_path / "gh"
    stub.write_text(GH_STUB)
    stub.chmod(0o755)
    env = {
        **git_env,
        "PATH": f"{tmp_path}:{git_env['PATH']}",
        "WORKFLOW_STATE": str(state),
        "WORKFLOW_LOG": str(log),
        "ARXII_BRANCH_IN_PLACE": "0",
    }
    issue = {
        "number": 42,
        "title": "Keep Existing Workflow!",
        "state": "OPEN",
        "body": BODY,
        "url": "https://github.com/example/repo/issues/42",
        "labels": [{"name": "feature"}],
        "assignees": [],
    }
    state.write_text(json.dumps(issue))

    class Workflow:
        def update(self, labels=(), assignees=(), body=BODY, **extra):
            issue.update(
                labels=[{"name": name} for name in ("feature", *labels)],
                assignees=[{"login": login} for login in assignees],
                body=body,
                **extra,
            )
            state.write_text(json.dumps(issue))

        def select_number(self, number):
            return subprocess.run(
                ["bash", str(SCRIPTS / "issue-workflow-state.sh"), number],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

        def run(self, script="issue-workflow-state.sh", *args):
            return subprocess.run(
                ["bash", str(SCRIPTS / script), "42", *args],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

        def calls(self):
            if not log.exists():
                return []
            return [json.loads(line) for line in log.read_text().splitlines()]

    result = Workflow()
    result.git = git
    result.repo, result.env, result.state = repo, env, state
    return result


def selected(workflow):
    result = workflow.run()
    assert result.returncode == 0, result.stderr
    assert all(
        call[:2] not in (["issue", "edit"], ["label", "create"]) for call in workflow.calls()
    )
    return json.loads(result.stdout)


def test_fresh_pickup(workflow):
    result = selected(workflow)
    assert result == {
        "issue": 42,
        "title": "Keep Existing Workflow!",
        "login": "test-user",
        "claim": "unclaimed",
        "phase": "pickup",
        "branch": None,
        "pr": None,
        "action": "pickup",
    }


@pytest.mark.parametrize("assignees", [("other-user",), ("test-user", "other-user")])
def test_claim_conflict(workflow, assignees):
    workflow.update(assignees=assignees)
    result = workflow.run()
    assert result.returncode == 3
    assert not any(call[:2] == ["issue", "edit"] for call in workflow.calls())


@pytest.mark.parametrize("assignees", [(), ("test-user",)])
def test_approved_resume_preserves_phase(workflow, assignees):
    workflow.update(labels=("status:spec-review", "spec:approved"), assignees=assignees)
    before = json.loads(workflow.state.read_text())
    assert selected(workflow)["phase"] == "implementation"
    result = workflow.run("start-work.sh", "--resume")
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["phase"] == "implementation"
    assert payload["branch"] == "feature-42-keep-existing-workflow"
    after = json.loads(workflow.state.read_text())
    assert before["body"] == after["body"]
    assert before["labels"] == after["labels"]
    assert after["assignees"] == [{"login": "test-user"}]
    edits = [call for call in workflow.calls() if call[:2] == ["issue", "edit"]]
    assert all(call == ["issue", "edit", "42", "--add-assignee", "test-user"] for call in edits)


@pytest.mark.parametrize("existing", [False, True])
def test_resume_branch_and_worktree_idempotence(workflow, existing):
    workflow.update(labels=("spec:approved",))
    if existing:
        workflow.git("branch", "fix-42-old-title")
        path = workflow.repo / ".claude/worktrees/custom-location"
        workflow.git("worktree", "add", str(path), "fix-42-old-title")
    first = workflow.run("start-work.sh", "--resume")
    assert first.returncode == 0, first.stderr
    second = workflow.run("start-work.sh", "--resume")
    assert second.returncode == 0, second.stderr
    assert json.loads(first.stdout) == json.loads(second.stdout)
    if existing:
        assert Path(json.loads(first.stdout)["worktree_path"]) == path


def test_resume_remote_branch(workflow):
    workflow.update(labels=("spec:approved",))
    workflow.git("branch", "fix-42-original-title")
    workflow.git("push", "origin", "fix-42-original-title")
    workflow.git("branch", "-D", "fix-42-original-title")
    workflow.git("update-ref", "-d", "refs/remotes/origin/fix-42-original-title")
    assert selected(workflow)["branch"] == "fix-42-original-title"
    result = workflow.run("start-work.sh", "--resume")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["branch"] == "fix-42-original-title"


@pytest.mark.parametrize("state", ["OPEN", "MERGED", "CLOSED"])
def test_pr_gate_owner(workflow, state):
    workflow.env["WORKFLOW_PRS"] = json.dumps(
        [
            {
                "number": 77,
                "state": state,
                "headRefName": "topic/custom-head",
                "closingIssuesReferences": [{"number": 42}],
            }
        ]
    )
    result = selected(workflow)
    assert result["action"] == "resume-pr"
    assert result["phase"] == "resume-pr"
    assert result["pr"] == 77
    assert result["branch"] == "topic/custom-head"
    assert all(call[:2] not in (["pr", "view"], ["pr", "checks"]) for call in workflow.calls())


def test_pr_lookup_fails_closed(workflow):
    workflow.env["PR_LOOKUP_FAIL"] = "1"
    assert workflow.run().returncode != 0


def test_ambiguous_branches(workflow):
    workflow.git("branch", "feature-42-first")
    workflow.git("branch", "fix-42-second")
    assert workflow.run().returncode != 0


def test_ambiguous_prs(workflow):
    workflow.env["WORKFLOW_PRS"] = json.dumps(
        [
            {
                "number": number,
                "state": "OPEN",
                "headRefName": f"topic/{number}",
                "closingIssuesReferences": [{"number": 42}],
            }
            for number in (77, 78)
        ]
    )
    assert workflow.run().returncode != 0


@pytest.mark.parametrize(
    ("label", "lane", "state", "phase"),
    [
        ("status:spec-draft", "lightweight", "complete", "lightweight-handoff"),
        ("status:implementing", "lightweight", "complete", "lightweight-implementation"),
        ("status:spec-draft", "standard", "awaiting-stakeholder", "discovery-awaiting"),
        ("status:spec-draft", "heavyweight", "complete", "technical-design"),
        ("status:spec-review", "standard", "complete", "await-approval"),
    ],
)
def test_discovery_routing(workflow, label, lane, state, phase):
    workflow.update(
        labels=(label,),
        body=BODY.replace("lane=standard;state=complete", f"lane={lane};state={state}"),
    )
    assert selected(workflow)["phase"] == phase


def test_discovery_assessment_without_marker(workflow):
    workflow.update(labels=("status:spec-draft",), body="Unassessed issue")
    assert selected(workflow)["phase"] == "discovery-assessment"


def test_resume_verifies_claim(workflow):
    workflow.update(labels=("spec:approved",))
    workflow.env["CLAIM_RACE"] = "1"
    assert workflow.run("start-work.sh", "--resume").returncode == 3
    assert not workflow.git("branch", "--list", "*-42-*").stdout.strip()


def test_fresh_one_argument_still_picks_up(workflow):
    workflow.update(body="Fresh issue")
    result = workflow.run("start-work.sh")
    assert result.returncode == 0, result.stderr
    assert "status:spec-draft" in [
        item["name"] for item in json.loads(workflow.state.read_text())["labels"]
    ]


def test_closed_issue_with_merged_pr(workflow):
    workflow.update(state="CLOSED")
    workflow.env["WORKFLOW_PRS"] = json.dumps(
        [
            {
                "number": 77,
                "state": "MERGED",
                "headRefName": "topic/finished",
                "closingIssuesReferences": [{"number": 42}],
            }
        ]
    )
    assert selected(workflow)["action"] == "resume-pr"


def test_closed_issue_without_pr(workflow):
    workflow.update(state="CLOSED")
    result = selected(workflow)
    assert result["phase"] == "closed"
    assert result["action"] == "stop"


def test_approval_precedes_discovery_history(workflow):
    workflow.update(labels=("status:spec-draft", "spec:approved"))
    assert selected(workflow)["phase"] == "implementation"


def test_resume_refuses_body_label_change_during_claim(workflow):
    workflow.update(labels=("spec:approved",))
    workflow.env["CLAIM_BODY_RACE"] = "1"
    assert workflow.run("start-work.sh", "--resume").returncode != 0
    assert not workflow.git("branch", "--list", "*-42-*").stdout.strip()


def test_fresh_refuses_concurrent_shared_claim(workflow):
    workflow.update(body="Fresh issue")
    workflow.env["CLAIM_SHARED"] = "1"
    assert workflow.run("start-work.sh").returncode == 3
    assert not (workflow.repo / ".claude/worktrees").exists()


def test_fetched_issue_identity(workflow):
    workflow.update(number=43)
    assert workflow.run().returncode != 0


def test_issue_scoped_lookup_ignores_other_issues(workflow):
    workflow.env["WORKFLOW_PRS"] = json.dumps(
        [
            {
                "number": 77,
                "state": "OPEN",
                "headRefName": "topic/correct",
                "closingIssuesReferences": [{"number": 42}],
            },
            {
                "number": 78,
                "state": "OPEN",
                "headRefName": "topic/unrelated",
                "closingIssuesReferences": [{"number": 43}],
            },
        ]
    )
    result = selected(workflow)
    assert result["pr"] == 77
    assert result["action"] == "resume-pr"


def test_repo_history_over_one_hundred_does_not_block_issue(workflow):
    workflow.env["WORKFLOW_PRS"] = json.dumps(
        [
            {
                "number": number,
                "state": "OPEN",
                "headRefName": f"topic/{number}",
                "closingIssuesReferences": [{"number": 43}],
            }
            for number in range(100)
        ]
    )
    assert selected(workflow)["action"] == "pickup"


def pr_page(nodes, more=False):
    return {
        "nodes": nodes,
        "pageInfo": {"hasNextPage": more, "endCursor": "next" if more else None},
    }


@pytest.mark.parametrize("lookup", ["ISSUE_PR_PAGES", "HEAD_PR_PAGES"])
def test_pr_found_on_second_page(workflow, lookup):
    head = "feature-42-existing"
    if lookup == "HEAD_PR_PAGES":
        workflow.git("branch", head)
    workflow.env[lookup] = json.dumps(
        [
            pr_page([], more=True),
            pr_page([{"number": 77, "state": "MERGED", "headRefName": head}]),
        ]
    )
    result = selected(workflow)
    assert result["pr"] == 77
    assert result["action"] == "resume-pr"


@pytest.mark.parametrize("lookup", ["ISSUE_PR_PAGES", "HEAD_PR_PAGES"])
def test_ambiguous_pr_on_second_page(workflow, lookup):
    head = "feature-42-existing"
    if lookup == "HEAD_PR_PAGES":
        workflow.git("branch", head)
    workflow.env[lookup] = json.dumps(
        [
            pr_page([{"number": 77, "state": "OPEN", "headRefName": head}], more=True),
            pr_page([{"number": 78, "state": "OPEN", "headRefName": head}]),
        ]
    )
    result = workflow.run()
    assert result.returncode != 0
    assert "multiple PRs" in result.stderr


def test_duplicate_pr_across_pages_and_lookups_is_not_ambiguous(workflow):
    workflow.git("branch", "feature-42-existing")
    pr = {"number": 77, "state": "OPEN", "headRefName": "feature-42-existing"}
    workflow.env["ISSUE_PR_PAGES"] = json.dumps([pr_page([pr], more=True), pr_page([pr])])
    workflow.env["HEAD_PR_PAGES"] = json.dumps([pr_page([pr])])
    assert selected(workflow)["pr"] == 77


def test_incomplete_pagination_fails_closed(workflow):
    workflow.env["ISSUE_PR_PAGES"] = json.dumps([pr_page([], more=True)])
    result = workflow.run()
    assert result.returncode != 0
    assert "incomplete" in result.stderr


def test_approval_sufficient_despite_malformed_discovery(workflow):
    workflow.update(
        labels=("spec:approved", "status:spec-draft"),
        body="<!-- discovery:lane=garbled;state=incomplete -->",
    )
    assert selected(workflow)["phase"] == "implementation"


@pytest.mark.parametrize("number", ["0", "00", "042", "00042", "-42", "+42"])
def test_canonical_issue_number_rejected_before_lookup(workflow, number):
    assert workflow.select_number(number).returncode != 0
    assert not workflow.calls()


@pytest.mark.parametrize(("owned", "existing_branch"), [(True, False), (False, True), (True, True)])
def test_existing_work_resumes_even_without_lane(workflow, owned, existing_branch):
    workflow.update(assignees=("test-user",) if owned else (), body="Unassessed issue")
    if existing_branch:
        workflow.git("branch", "feature-42-existing")
    result = selected(workflow)
    assert result["phase"] == "pickup"
    assert result["action"] == "resume"


def test_concurrent_closure_refused_before_claim(workflow):
    workflow.update(labels=("spec:approved",))
    workflow.env["CLOSE_BEFORE_CLAIM"] = "1"
    result = workflow.run("start-work.sh", "--resume")
    assert result.returncode != 0
    assert not any(call[:2] == ["issue", "edit"] for call in workflow.calls())
    assert not workflow.git("branch", "--list", "*-42-*").stdout.strip()
