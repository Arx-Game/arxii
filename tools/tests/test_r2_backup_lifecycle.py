"""Which delete rules the deploy leaves on the Cloudflare R2 bucket (#2236, #3152).

``recent/`` holds the later dumps of a day whose first dump is in ``db/``. Its delete rule
is always wanted, so the extra dumps never add up. The switch adds the rules for ``db/``
and ``weekly/`` and nothing else ever has one.

The real script runs here. Only ``curl`` is a stand-in: it keeps the bucket's rules in a
file and answers as Cloudflare's lifecycle API does.
"""

from __future__ import annotations

from collections.abc import Callable
import json
import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "infra/scripts/r2_backup_lifecycle.sh"
DAY = 86400
PERMISSION = "Workers R2 Storage: Edit"

# GET answers the rules in $RULES, PUT replaces them. $GET_STATUS and $PUT_STATUS make a
# request answer that HTTP status and change nothing, "down" makes curl itself fail,
# PUT_STATUS=ignored answers 200 without keeping the rules, and GET_STATUS=first makes only
# the first request fail.
CURL = """#!/usr/bin/env bash
method=""; body=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -X) method="$2"; shift ;;
    --data-binary) body="$(cat "${2#@}")"; shift ;;
  esac
  shift
done
echo "$method" >> "$CALLS"
status="${GET_STATUS:-200}"; [[ "$method" != PUT ]] || status="${PUT_STATUS:-200}"
if [[ "$status" == first ]]; then
  status=503; [[ "$(wc -l < "$CALLS")" -eq 1 ]] || status=200
fi
[[ "$status" != down ]] || { echo "curl: (7) Failed to connect" >&2; exit 7; }
if [[ "$status" == ignored ]]; then status=200
elif [[ "$status" != 200 ]]; then
  printf '{"success":false,"errors":[{"code":10000,"message":"Authentication error"}]}'
  printf '\\n%s' "$status"; exit 0
elif [[ "$method" == PUT ]]; then jq -c '.rules' <<<"$body" > "$RULES"
fi
jq -c '{success: true, result: {rules: .}}' "$RULES"
printf '%s' "$status"
"""


def delete_rule(prefix: str, days: int, name: str = "") -> dict:
    return {
        "id": name or f"delete {prefix!r}",
        "enabled": True,
        "conditions": {"prefix": prefix},
        "deleteObjectsTransition": {"condition": {"type": "Age", "maxAge": days * DAY}},
    }


MULTIPART = {
    "id": "Default Multipart Abort Rule",
    "enabled": True,
    "conditions": {"prefix": ""},
    "abortMultipartUploadsTransition": {"condition": {"type": "Age", "maxAge": 7 * DAY}},
}
DAILY = delete_rule("db/", 14, "expire-daily-dumps")
RECENT = delete_rule("recent/", 3, "expire-recent-dumps")
WEEKLY = delete_rule("weekly/", 56, "expire-weekly-dumps")


class Run:
    def __init__(self, result: subprocess.CompletedProcess[str], rules: list, calls: list):
        self.code = result.returncode
        self.out = result.stdout + result.stderr
        self.rules = rules
        self.calls = calls

    @property
    def deletes(self) -> dict[str, float]:
        """Prefix to age in days, for every rule on the bucket that deletes."""
        return {
            rule["conditions"]["prefix"]: rule["deleteObjectsTransition"]["condition"]["maxAge"]
            / DAY
            for rule in self.rules
            if "deleteObjectsTransition" in rule
        }

    @property
    def keeps_multipart_rule(self) -> bool:
        return MULTIPART in self.rules


@pytest.fixture
def deploy(tmp_path: Path) -> Callable[..., Run]:
    """Press the button for a bucket that has ``rules`` on it."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "curl").write_text(CURL)
    (bin_dir / "curl").chmod(0o755)
    rules_file, calls = tmp_path / "rules", tmp_path / "calls"

    def _deploy(rules: list[dict], *, switch: bool, **extra: str) -> Run:
        rules_file.write_text(json.dumps(rules))
        calls.write_text("")
        result = subprocess.run(
            ["bash", str(SCRIPT), str(switch).lower(), "account", "offsite"],
            env={
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "CLOUDFLARE_API_TOKEN": "stand-in-token",
                "RULES": str(rules_file),
                "CALLS": str(calls),
                **extra,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        assert "stand-in-token" not in result.stdout + result.stderr
        return Run(result, json.loads(rules_file.read_text()), calls.read_text().split())

    return _deploy


def test_the_first_deploy_sets_the_recent_rule_and_no_other(deploy):
    run = deploy([MULTIPART], switch=False)

    assert run.code == 0, run.out
    assert run.deletes == {"recent/": 3}
    assert run.keeps_multipart_rule


def test_with_the_switch_on_all_three_rules_are_set(deploy):
    run = deploy([MULTIPART, RECENT], switch=True)

    assert run.code == 0, run.out
    assert run.deletes == {"db/": 14, "recent/": 3, "weekly/": 56}
    assert run.keeps_multipart_rule


def test_the_emergency_stop_removes_db_and_weekly_and_keeps_recent(deploy):
    on = deploy([MULTIPART], switch=True)

    run = deploy(on.rules, switch=False)

    assert run.code == 0, run.out
    assert run.deletes == {"recent/": 3}
    assert run.keeps_multipart_rule


@pytest.mark.parametrize("prefix", ["monthly/", "", "arx1/", "media/", "recent", "somewhere/"])
@pytest.mark.parametrize("switch", [False, True])
def test_a_delete_rule_for_any_other_prefix_is_removed(deploy, prefix, switch):
    run = deploy([MULTIPART, RECENT, delete_rule(prefix, 30)], switch=switch)

    assert run.code == 0, run.out
    assert set(run.deletes) == ({"db/", "recent/", "weekly/"} if switch else {"recent/"})


def test_a_recent_rule_that_is_off_or_has_another_age_is_put_right(deploy):
    for wrong in ({**RECENT, "enabled": False}, delete_rule("recent/", 90, RECENT["id"])):
        run = deploy([MULTIPART, wrong], switch=False)

        assert run.code == 0, run.out
        assert RECENT in run.rules


def test_rules_that_already_match_are_not_sent_again(deploy):
    # R2 may leave out the prefix of a rule for the whole bucket.
    for multipart in (MULTIPART, {**MULTIPART, "conditions": {}}):
        run = deploy([multipart, RECENT], switch=False)

        assert run.code == 0, run.out
        assert run.calls == ["GET"]


@pytest.mark.parametrize("status", ["403", "down", "ignored"])
def test_a_recent_rule_that_cannot_be_set_warns_and_the_deploy_goes_on(deploy, status):
    run = deploy([MULTIPART], switch=False, PUT_STATUS=status)

    assert run.code == 0, run.out
    warnings = [line for line in run.out.splitlines() if "WARNING" in line]
    assert any("recent/" in line and PERMISSION in line for line in warnings), run.out


@pytest.mark.parametrize("left", [DAILY, WEEKLY, delete_rule("monthly/", 30)])
@pytest.mark.parametrize("status", ["403", "down", "ignored"])
def test_a_stop_that_does_not_reach_the_bucket_fails_the_deploy(deploy, left, status):
    """The bucket goes on deleting dumps the repository says are kept."""
    run = deploy([MULTIPART, RECENT, left], switch=False, PUT_STATUS=status)

    assert run.code != 0
    assert left["conditions"]["prefix"] in run.out
    assert PERMISSION in run.out


def test_a_stop_is_sent_when_the_rules_cannot_be_read_first(deploy):
    """The rules sent delete only from recent/, so the bucket can only keep more."""
    run = deploy([MULTIPART, DAILY, RECENT, WEEKLY], switch=False, GET_STATUS="first")

    assert run.code == 0, run.out
    assert run.deletes == {"recent/": 3}
    assert run.calls == ["GET", "PUT", "GET"]


@pytest.mark.parametrize("put", ["200", "403", "down"])
@pytest.mark.parametrize("get", ["403", "down"])
def test_a_stop_that_cannot_be_confirmed_fails_the_deploy(deploy, get, put):
    """No read says that db/ and weekly/ are kept, so the deploy does not say so either."""
    run = deploy([MULTIPART, DAILY, WEEKLY], switch=False, GET_STATUS=get, PUT_STATUS=put)

    assert run.code != 0
    assert "PUT" in run.calls
    assert "db/" in run.out
    assert "weekly/" in run.out
    assert PERMISSION in run.out


@pytest.mark.parametrize("refusal", [{"GET_STATUS": "403"}, {"PUT_STATUS": "403"}])
def test_with_the_switch_on_a_refusal_fails_the_deploy(deploy, refusal):
    run = deploy([MULTIPART], switch=True, **refusal)

    assert run.code != 0
    assert PERMISSION in run.out
