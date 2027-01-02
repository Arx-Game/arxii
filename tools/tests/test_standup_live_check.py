"""A press picks its version (#6241) and ends with checks of the live site (#2236).

The real ``standup.sh`` runs here against stand-ins for everything that leaves
the machine: ``tofu``, ``ansible-playbook``, ``ssh`` and Cloudflare's API. The
``ssh`` stand-in runs the command it is given on this machine, so ``smoke.sh``
arrives the way it does on the server, and its own ``curl``, ``openssl`` and
``systemctl`` are stand-ins that answer as a healthy or a broken server would.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

_REPO = Path(__file__).resolve().parents[2]
FQDN = "play.standin.example"

TOFU_OUTPUTS = {
    "instance_ipv4": "192.0.2.10",
    "web_fqdn": FQDN,
    "telnet_fqdn": "telnet.standin.example",
    "archive_fqdn": "",
    "backups_bucket": "backups",
    "backups_s3_endpoint": "https://objects.standin.example",
    "region": "standin",
    "r2_offsite_bucket": "offsite",
    "r2_s3_endpoint": "https://r2.standin.example",
    "tls_telnet_port": 4103,
    "backup_retention_r2_enabled": False,
    "cloudflare_account_id": "standin",
    "cloudflare_ipv4_cidrs": [],
    "cloudflare_ipv6_cidrs": [],
    "ssh_admin_cidrs": [],
    "authorized_keys": [],
    "backup_writer_access_key": "standin",
    "backup_writer_secret_key": "standin",
}

STAND_INS = {
    "tofu": 'echo "tofu $2" >> "$CALLS"\n[ "$2" = output ] && cat "$OUTPUTS"\nexit 0',
    "ansible-playbook": 'echo converge >> "$CALLS"\nexit "${CONVERGE_EXIT:-0}"',
    # wait_for_tcp asks `timeout 5 bash -c ...` whether the port is open.
    "timeout": 'case "$*" in *dev/tcp*) exit 0;; esac\nshift; exec "$@"',
    "ssh": """for last in "$@"; do :; done
[ "$last" = true ] && exit 0
echo "check $last" >> "$CALLS"
[ -n "$SSH_DOWN" ] && { echo "ssh: connect to host: Connection timed out" >&2; exit 255; }
bash -c "$last"; code=$?
exit "${SSH_EXIT:-$code}\"""",
    "systemctl": "exit 0",
    "openssl": '[ "$1" = rand ] && { echo key; exit; }\necho "-----BEGIN CERTIFICATE-----"',
    # $CALLS counts the front page requests, so a site can come up late.
    "curl": """for url in "$@"; do :; done
case "$url" in
  # Cloudflare's rules of a bucket that has none.
  */client/v4/*) printf '{"success":true,"result":{"rules":[]}}\\n200' ;;
  */ws/) printf 101 ;;
  */static/*) printf 200 ;;
  https://github.com/*/releases/latest) [ -n "$GITHUB_DOWN" ] && exit 22
     [ -n "$GITHUB_ODD" ] && { printf '%s' "$GITHUB_ODD"; exit; }
     printf '%s' "${url%/latest}${NEWEST_RELEASE:+/tag/$NEWEST_RELEASE}" ;;
  */admin/login/) printf '302 https://play.standin.example/login?next=%%2Fadmin%%2F' ;;
  *) echo page >> "$CALLS"
     if [ "$(grep -c '^page' "$CALLS")" -ge "${UP_ON_ATTEMPT:-1}" ]; then
       printf '<div id="root"></div>\\n200'
     else printf 'Bad gateway\\n502'; fi ;;
esac""",
}


class Deploy:
    """One press of the button, with stand-ins on the PATH."""

    def __init__(self, tmp_path: Path) -> None:
        self.calls = tmp_path / "calls"
        self.summary = tmp_path / "summary.md"
        self.infra = tmp_path / "infra"
        shutil.copytree(_REPO / "infra/scripts", self.infra / "scripts")
        shutil.copytree(_REPO / "infra/r2", self.infra / "r2")
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        for name, body in STAND_INS.items():
            script = bin_dir / name
            script.write_text(f"#!/bin/bash\n{body}\n")
            script.chmod(0o755)
        outputs = tmp_path / "outputs.json"
        outputs.write_text(json.dumps({k: {"value": v} for k, v in TOFU_OUTPUTS.items()}))
        needed = [
            "LINODE_TOKEN",
            "CLOUDFLARE_API_TOKEN",
            "TF_STATE_BUCKET",
            "TF_STATE_ENDPOINT",
            "TF_STATE_REGION",
            "TF_STATE_KEY",
            "TF_STATE_S3_ACCESS_KEY",
            "TF_STATE_S3_SECRET_KEY",
            "ARXII_PG_PASSWORD",
            "ARXII_DJANGO_SECRET_KEY",
            "ARXII_MFA_SECRETS_KEY",
            "ARXII_CLOUDINARY_CLOUD_NAME",
            "ARXII_CLOUDINARY_API_KEY",
            "ARXII_CLOUDINARY_API_SECRET",
            "ARXII_RESEND_API_KEY",
            "ARXII_R2_ACCESS_KEY_ID",
            "ARXII_R2_SECRET_ACCESS_KEY",
            "ARXII_OFFBOX_ALERT_TOKEN",
            "ARXII_CADDY_CF_DNS_TOKEN",
            "ARXII_DJANGO_SUPERUSER_PASSWORD",
        ]
        self.env = dict.fromkeys(needed, "standin") | {
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "HOME": str(tmp_path),
            "TF_STATE_BOOTSTRAPPED": "1",
            "TF_VAR_ssh_admin_cidrs": '["192.0.2.0/24"]',
            "TF_VAR_state_bucket_label": "backups",
            "TF_VAR_domain": "standin.example",
            "CALLS": str(self.calls),
            "OUTPUTS": str(outputs),
            "SMOKE_RETRY_S": "0",
            "GITHUB_ACTIONS": "true",
            "GITHUB_STEP_SUMMARY": str(self.summary),
        }

    def press(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.infra / "scripts/standup.sh"), *args],
            env=self.env | env,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    def deployed_ref(self) -> tuple[str, bool]:
        """The release the converge was told to check out, and whether nobody typed it."""
        text = (self.infra / "ansible/inventory/group_vars/arxii_prod.yml").read_text()
        told = yaml.safe_load(text)
        return told["app_ref"], told["app_ref_is_latest"]

    def steps(self) -> list[str]:
        lines = self.calls.read_text().splitlines() if self.calls.exists() else []
        return [line for line in lines if line != "page"]


@pytest.fixture
def deploy(tmp_path: Path) -> Deploy:
    return Deploy(tmp_path)


def test_a_healthy_deploy_is_green_and_shows_every_check(deploy):
    run = deploy.press()

    assert run.returncode == 0, run.stdout + run.stderr
    # Once, after the converge, against the live name with the certificate checked.
    assert deploy.steps() == [
        "tofu init",
        "tofu apply",
        "tofu output",
        "converge",
        f"check TLS_TELNET_PORT='4103' bash -s -- 127.0.0.1 '{FQDN}'",
    ]
    summary = deploy.summary.read_text()
    assert "The deploy finished and the live site passed every check." in summary
    assert summary.count("  PASS  ") == 13
    assert "FAIL" not in summary


def test_a_site_that_needs_a_moment_is_still_green(deploy):
    run = deploy.press(UP_ON_ATTEMPT="3")

    assert run.returncode == 0, run.stdout + run.stderr
    assert "passed every check" in deploy.summary.read_text()


def test_a_broken_site_turns_the_run_red_and_undoes_nothing(deploy):
    run = deploy.press(UP_ON_ATTEMPT="99")

    assert run.returncode == 1
    told = (
        "The deploy finished, but the live site failed 2 of its checks. "
        "The new version is live and nothing was undone."
    )
    assert f"::error title=Live site check::{told}" in run.stdout
    assert told in deploy.summary.read_text()
    assert "FAIL  GET / -> 502" in deploy.summary.read_text()
    # Three tries of the check, and nothing else after the converge.
    after = deploy.steps()[deploy.steps().index("converge") + 1 :]
    assert len(after) == 3
    assert all(step.startswith("check ") for step in after)


def test_a_server_that_cannot_be_reached_is_said_plainly(deploy):
    run = deploy.press(SSH_DOWN="1")

    assert run.returncode == 1
    assert "but the live site could not be checked" in deploy.summary.read_text()


def test_a_connection_lost_after_the_checks_still_ends_with_a_message(deploy):
    """Every check passed, and then ssh itself reported an error."""
    run = deploy.press(SSH_EXIT="255")

    assert run.returncode == 1
    assert "::error title=Live site check::" in run.stdout
    assert "but the live site could not be checked" in deploy.summary.read_text()


def test_a_failed_converge_is_not_followed_by_a_check(deploy):
    run = deploy.press(CONVERGE_EXIT="2")

    assert run.returncode == 2
    assert deploy.steps()[-1] == "converge"
    assert not deploy.summary.exists()


def test_a_dry_run_checks_nothing(deploy):
    run = deploy.press("--dry-run")

    assert run.returncode == 0
    assert deploy.steps() == []


def test_an_ordinary_press_deploys_the_newest_release(deploy):
    run = deploy.press(NEWEST_RELEASE="v0.3.0")

    assert run.returncode == 0, run.stdout + run.stderr
    assert deploy.deployed_ref() == ("v0.3.0", True)
    assert "::notice title=Deployed version::v0.3.0" in run.stdout


def test_a_typed_version_is_deployed_instead_of_the_newest(deploy):
    run = deploy.press(NEWEST_RELEASE="v0.3.0", ARXII_APP_REF="v0.2.0")

    assert run.returncode == 0, run.stdout + run.stderr
    assert deploy.deployed_ref() == ("v0.2.0", False)


def test_main_is_deployed_until_a_release_exists(deploy):
    run = deploy.press()

    assert run.returncode == 0, run.stdout + run.stderr
    assert deploy.deployed_ref() == ("main", False)


def test_a_press_that_cannot_learn_the_newest_release_changes_nothing(deploy):
    run = deploy.press(NEWEST_RELEASE="v0.3.0", GITHUB_DOWN="1")

    assert run.returncode == 1
    assert "could not ask GitHub for the newest release" in run.stderr
    assert deploy.steps() == []


def test_an_answer_that_names_no_release_changes_nothing(deploy):
    run = deploy.press(GITHUB_ODD="https://github.com/login")

    assert run.returncode == 1
    assert "did not name the newest release (answered 'https://github.com/login')" in run.stderr
    assert deploy.steps() == []


def test_a_dry_run_names_the_version_it_would_deploy(deploy):
    run = deploy.press("--dry-run", NEWEST_RELEASE="v0.3.0")

    assert run.returncode == 0
    assert "app_ref=v0.3.0" in run.stdout
    assert "::notice title=Deployed version::none (dry run)" in run.stdout
