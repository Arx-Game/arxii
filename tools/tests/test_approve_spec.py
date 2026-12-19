"""Exercise approval through the real shell helper with an offline GitHub stand-in."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools/skills/issue-to-merged-pr/scripts/approve-spec.sh"
FLAGS = ["--explicit-chat-approval", "--personal-session"]
BODY = """## Discovery assessment
- Outcome: bounded change.
- Success signal: check passes.
- Stakeholder provenance: explicit personal conversation.
- Impact: reversible workflow change.
- Lane rationale: existing behavior.
<!-- discovery:lane=standard;state=complete -->
<!-- spec:start -->
### Goal
Approve the bounded change.
<!-- spec:end -->
"""
HEAVYWEIGHT_BODY = BODY.replace("lane=standard", "lane=heavyweight")
GH = """#!/usr/bin/env python3
import json, os, pathlib, sys
root = pathlib.Path(os.environ['STUB_ROOT'])
args = sys.argv[1:]
with (root / 'calls').open('a') as out:
    out.write(json.dumps(args) + '\\n')
config = json.loads((root / 'config').read_text())
if args[:2] == ['issue', 'view']:
    counter = root / 'counter'
    index = int(counter.read_text()) if counter.exists() else 0
    counter.write_text(str(index + 1))
    snapshots = config['snapshots']
    snapshot = snapshots[min(index, len(snapshots) - 1)]
    if snapshot is None:
        sys.exit(1)
    print(json.dumps(snapshot))
elif args[:2] == ['api', 'user']:
    if config.get('auth_fail'):
        sys.exit(1)
    print('owner')
elif args[0] == 'api' and 'permission' in args[1]:
    print(json.dumps({'permission': config.get('permission', 'write')}))
elif args[:2] == ['issue', 'edit']:
    sys.exit(config.get('edit_exit', 0))
else:
    sys.exit('unexpected call: ' + repr(args))
"""


def issue(**changes):
    """Return the complete relevant issue snapshot."""
    payload = {
        "id": "I_example",
        "number": 1234,
        "title": "Bounded workflow change",
        "url": "https://github.com/Arx-Game/arxii/issues/1234",
        "state": "OPEN",
        "body": BODY,
        "labels": [{"name": "status:designing"}],
        "assignees": [{"login": "owner"}],
    }
    payload.update(changes)
    return payload


def approved(payload=None):
    """Add only the intended approval label to a snapshot."""
    payload = dict(payload or issue())
    payload["labels"] = [*payload["labels"], {"name": "spec:approved"}]
    return payload


@pytest.fixture
def run_approval(tmp_path):
    stub = tmp_path / "gh"
    stub.write_text(GH)
    stub.chmod(0o755)

    def run(snapshots=None, flags=FLAGS, arguments=None, **config):
        (tmp_path / "config").write_text(
            json.dumps(
                {
                    "snapshots": snapshots or [issue(), issue(), approved()],
                    **config,
                }
            )
        )
        for name in ("calls", "counter"):
            (tmp_path / name).unlink(missing_ok=True)
        result = subprocess.run(
            ["bash", str(SCRIPT), *(arguments or ["1234", *flags])],
            cwd=ROOT,
            env={
                **os.environ,
                "PATH": f"{tmp_path}:{os.environ['PATH']}",
                "STUB_ROOT": str(tmp_path),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        calls_file = tmp_path / "calls"
        calls = (
            [json.loads(line) for line in calls_file.read_text().splitlines()]
            if calls_file.exists()
            else []
        )
        return result, calls

    return run


def writes(calls):
    return [call for call in calls if call[:2] == ["issue", "edit"]]


def test_chat_approval_adds_label_once(run_approval):
    result, calls = run_approval()
    assert result.returncode == 0, result.stderr
    assert len(writes(calls)) == 1
    assert writes(calls)[0] == ["issue", "edit", "1234", "--add-label", "spec:approved"]
    assert sum(call[:2] == ["issue", "view"] for call in calls) == 3


def test_board_in_progress_marker_is_not_a_second_phase(run_approval):
    """Regression for #5210.

    The board automation adds ``status:in-progress`` beside the phase label; it is an
    activity marker, not a phase, so approval still proceeds.
    """
    labels = [{"name": "status:spec-review"}, {"name": "status:in-progress"}]
    current = issue(labels=labels)
    result, calls = run_approval([current, current, approved(current)])
    assert result.returncode == 0, result.stderr
    assert len(writes(calls)) == 1


def test_existing_label_needs_no_receipt_or_identity_lookup(run_approval):
    result, calls = run_approval(
        [approved(issue(number=5678))],
        flags=[],
        auth_fail=True,
    )
    assert result.returncode != 0
    assert len(calls) == 1
    assert "issue number" in result.stderr.lower()


def test_existing_label_needs_no_auth_flags_or_history(run_approval):
    result, calls = run_approval([approved()], flags=[], auth_fail=True)
    assert result.returncode == 0, result.stderr
    assert len(calls) == 1
    assert "already present" in result.stdout


def test_missing_explicit_approval_refuses(run_approval):
    result, calls = run_approval(flags=[])
    assert result.returncode != 0
    assert not writes(calls)


@pytest.mark.parametrize("flags", [FLAGS[:1], FLAGS[1:]])
def test_incomplete_chat_attestations_refuse(run_approval, flags):
    result, calls = run_approval(flags=flags)
    assert result.returncode != 0
    assert not writes(calls)


@pytest.mark.parametrize("number", ["0", "01234"])
def test_zero_and_leading_zero_arguments_refuse_without_reading_github(run_approval, number):
    result, calls = run_approval(arguments=[number, *FLAGS])
    assert result.returncode != 0
    assert calls == []


@pytest.mark.parametrize("permission", ["read", "triage", "none", "", "unknown"])
def test_insufficient_permission_never_writes(run_approval, permission):
    result, calls = run_approval(permission=permission)
    assert result.returncode != 0
    assert not writes(calls)


@pytest.mark.parametrize("permission", ["maintain", "admin", "write"])
def test_repository_write_permissions(run_approval, permission):
    result, _ = run_approval(permission=permission)
    assert result.returncode == 0, result.stderr


def test_complete_heavyweight_discovery_can_be_approved(run_approval):
    heavyweight = issue(body=HEAVYWEIGHT_BODY)
    result, calls = run_approval([heavyweight, heavyweight, approved(heavyweight)])
    assert result.returncode == 0, result.stderr
    assert len(writes(calls)) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"state": "CLOSED"},
        {"assignees": []},
        {"assignees": [{"login": "other"}]},
        {"assignees": [{"login": "owner"}, {"login": "other"}]},
        {"labels": []},
        {"labels": [{"name": "status:designing"}, {"name": "status:implementing"}]},
        {"body": BODY.replace("lane=standard", "lane=lightweight")},
        {"body": BODY.replace("state=complete", "state=awaiting-stakeholder")},
        {"body": BODY.replace("- Outcome: bounded change.\n", "")},
        {"body": BODY.split("<!-- spec:start -->")[0]},
        {"body": BODY.replace("### Goal\nApprove the bounded change.", "   ")},
        {"body": BODY + "<!-- spec:start -->extra<!-- spec:end -->"},
    ],
)
def test_invalid_initial_state_never_writes(run_approval, changes):
    result, calls = run_approval([issue(**changes)])
    assert result.returncode != 0
    assert not writes(calls)


@pytest.mark.parametrize(
    "changes",
    [
        {"body": BODY + "Concurrent edit"},
        {"title": "Renamed"},
        {"number": 5678},
        {"id": "I_other"},
        {"url": "https://example.com"},
        {"state": "CLOSED"},
        {"assignees": [{"login": "other"}]},
        {"labels": [{"name": "status:designing"}, {"name": "new-label"}]},
    ],
)
def test_body_or_claim_change_refuses(run_approval, changes):
    result, calls = run_approval([issue(), issue(**changes)])
    assert result.returncode != 0
    assert not writes(calls)


def test_concurrent_approval_is_reconciled_without_a_write(run_approval):
    result, calls = run_approval([issue(), approved()])
    assert result.returncode == 0, result.stderr
    assert not writes(calls)


def test_failed_reread_reports_unknown(run_approval):
    result, calls = run_approval([issue(), issue(), None])
    assert result.returncode != 0
    assert len(writes(calls)) == 1
    assert "verification is unknown" in result.stderr.lower()


@pytest.mark.parametrize("last", [issue(), approved(issue(body=BODY + "Changed"))])
def test_postwrite_uncertainty_is_not_success(run_approval, last):
    result, calls = run_approval([issue(), issue(), last])
    assert result.returncode != 0
    assert len(writes(calls)) == 1
    assert "rerun" in result.stderr.lower()


def test_failed_write_reports_unknown_and_rerun_reconciles(run_approval):
    result, calls = run_approval(edit_exit=1)
    assert result.returncode != 0
    assert "unknown" in result.stderr.lower()
    assert len(writes(calls)) == 1
    retry, calls = run_approval([approved()], flags=[])
    assert retry.returncode == 0
    assert not writes(calls)
