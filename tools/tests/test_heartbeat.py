"""The server's heartbeat reports every problem it finds in one alert (#2236).

The real templates are rendered and run. ``df``, ``systemctl`` and ``curl`` are
stand-ins on ``PATH``; the absolute paths the script uses are pointed into the
test's own folder. Jinja is not installed here, so ``render`` does the three forms
these templates use and fails on any other.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import time

import pytest

ROLE = Path(__file__).resolve().parents[2] / "infra/ansible/roles/offbox_alerting"
URL = "https://ping.example.test/check"
ROOT_DISK = "/dev/sda 82000000 {used} {free} {percent}% /"
DATA_DISK = "/dev/sdc 41000000 {used} {free} {percent}% /data"

DF = """#!/usr/bin/env bash
[[ -z "${DF_FAILS:-}" ]] || exit 1
case " $* " in *" -i "*) cat "$STUB/inodes" ;; *) cat "$STUB/space" ;; esac
"""
SYSTEMCTL = "#!/usr/bin/env bash\nexit 1\n"  # no unit is in a failed state
CURL = '#!/usr/bin/env bash\nprintf \'%s\\n\' "$@" > "$STUB/curl.$$"\n[[ -z "${CURL_FAILS:-}" ]]\n'


def render(text: str, variables: dict[str, str]) -> str:
    def value(match: re.Match[str]) -> str:
        expression = match[1]
        if expression == "'{#'":
            return "{#"
        name, _, default = expression.partition(" | default(")
        return variables.get(name, default.strip("')")) if default else variables[name]

    # Outside an expression these open a Jinja block or comment on the server.
    assert not re.search(r"\{[%#]", text.replace("{{ '{#' }}", ""))
    return re.sub(r"\{\{ (.+?) \}\}", value, text)


def disk(line: str, percent: int, free_kb: int = 20_000_000) -> str:
    return line.format(used=1, free=free_kb, percent=percent)


class Box:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.stamps = root / "stamps"
        self.units = root / "units"
        for folder in (self.stamps, self.units, root / "bin"):
            folder.mkdir()
        for name, text in (("df", DF), ("systemctl", SYSTEMCTL), ("curl", CURL)):
            self._program(root / "bin" / name, text)

        variables = {"backups_stamp_dir": str(self.stamps), "ttc_game_dir": str(root)}
        for line in (ROLE / "defaults/main.yml").read_text().splitlines():
            name, sep, value = line.partition(": ")
            if sep and name.startswith("offbox_"):
                variables[name] = render(value.split("  #")[0].strip().strip('"'), variables)
        variables["offbox_slice_name"] = "no-such.slice"

        for name in ("arxii-alert", "arxii-heartbeat"):
            text = render((ROLE / f"templates/{name}.sh.j2").read_text(), variables)
            text = text.replace("/usr/local/sbin/arxii-alert", str(root / "arxii-alert"))
            text = text.replace("/etc/systemd/system", str(self.units))
            text = text.replace("/run/arxii-disk-warned", str(root / "disk-warned"))
            self._program(root / name, text)

    @staticmethod
    def _program(path: Path, text: str) -> None:
        path.write_text(text)
        path.chmod(0o755)

    def backup(self, age_hours: int) -> None:
        (self.units / "arxii-backup.service").touch()
        then = time.time() - age_hours * 3600
        for name in ("backup-ok", "backup-retention-ok"):
            (self.stamps / name).touch()
            os.utime(self.stamps / name, (then, then))

    def beat(self, *disks: str, inodes_percent: int = 3, **extra: str) -> list[list[str]]:
        """Run the heartbeat once and return the arguments of every ``curl`` call."""
        header = "Filesystem 1024-blocks Used Available Capacity Mounted-on\n"
        (self.root / "space").write_text(header + "".join(f"{d}\n" for d in disks))
        (self.root / "inodes").write_text(header + f"/dev/sda 500 1 499 {inodes_percent}% /\n")
        for sent in self.root.glob("curl.*"):
            sent.unlink()
        subprocess.run(
            ["bash", str(self.root / "arxii-heartbeat")],
            env={
                "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}",
                "STUB": str(self.root),
                "OFFBOX_ALERT_TOKEN": URL,
                **extra,
            },
            check=False,
        )
        return [p.read_text().rstrip("\n").split("\n") for p in self.root.glob("curl.*")]


@pytest.fixture
def box(tmp_path: Path) -> Box:
    return Box(tmp_path)


def message(calls: list[list[str]]) -> str:
    """The text of the one alert that was sent, and no healthy ping beside it."""
    assert len(calls) == 1, calls
    args = calls[0]
    assert f"{URL}/fail" in args
    return "\n".join(args[args.index("-d") + 1 :])


def test_disks_under_the_limit_send_the_healthy_ping(box: Box):
    box.backup(age_hours=1)

    calls = box.beat(disk(ROOT_DISK, 74), disk(DATA_DISK, 10))

    assert calls == [["-fsS", "-m", "10", URL]]


def test_a_full_disk_is_named_with_how_full_it_is_and_what_is_free(box: Box):
    sent = message(box.beat(disk(ROOT_DISK, 40), disk(DATA_DISK, 75, free_kb=10_485_760)))

    assert sent == "disk /data is 75% full, 10.0 GB free"


def test_a_disk_out_of_inodes_is_reported(box: Box):
    sent = message(box.beat(disk(ROOT_DISK, 40), inodes_percent=90))

    assert sent == "disk / has used 90% of its inodes, 499 free"


def test_a_full_disk_does_not_hide_a_stale_backup(box: Box):
    """Regression for the heartbeat stopping at its first alert."""
    box.backup(age_hours=1000)

    sent = message(box.beat(disk(ROOT_DISK, 80, free_kb=16_777_216)))

    assert "disk / is 80% full, 16.0 GB free" in sent
    assert "backups not succeeding: backup-ok (last success 1000h ago)" in sent


def test_a_check_that_errors_does_not_lose_what_was_already_found(box: Box):
    (box.root / "server").mkdir()
    (box.root / "server/ssl.cert").write_text("not a certificate\n")

    sent = message(box.beat(disk(ROOT_DISK, 80)))

    assert sent.startswith("disk / is 80% full")
    assert "a heartbeat check stopped with an error" in sent


def test_a_disk_warning_is_posted_once_a_day_and_the_check_recovers_between(box: Box):
    """Regression for a lasting disk warning keeping the check down, hiding a dead server."""
    full = disk(ROOT_DISK, 80)
    healthy = [["-fsS", "-m", "10", URL]]

    assert message(box.beat(full)).startswith("disk /")
    assert box.beat(full) == healthy

    yesterday = time.time() - 25 * 3600
    os.utime(box.root / "disk-warned", (yesterday, yesterday))
    assert message(box.beat(full)).startswith("disk /")


def test_a_disk_warning_that_did_not_arrive_is_posted_again_at_the_next_run(box: Box):
    """Regression for a failed post being recorded as sent, silencing the disk for a day."""
    full = disk(ROOT_DISK, 80)

    box.beat(full, CURL_FAILS="1")

    assert message(box.beat(full)).startswith("disk /")


@pytest.mark.parametrize(
    "later",
    [
        [disk(ROOT_DISK, 85), disk(DATA_DISK, 10)],  # much fuller
        [disk(ROOT_DISK, 80), disk(DATA_DISK, 76)],  # a second disk
    ],
)
def test_a_worse_disk_state_is_posted_the_same_day(box: Box, later: list[str]):
    """Regression for the daily limit keeping a filling disk or a second disk quiet."""
    box.beat(disk(ROOT_DISK, 80), disk(DATA_DISK, 10))

    assert "disk " in message(box.beat(*later))
    assert box.beat(*later) == [["-fsS", "-m", "10", URL]]


def test_a_slightly_fuller_disk_waits_for_the_daily_post(box: Box):
    box.beat(disk(ROOT_DISK, 80))

    assert box.beat(disk(ROOT_DISK, 84)) == [["-fsS", "-m", "10", URL]]


def test_disks_that_stop_being_readable_are_posted_the_same_day(box: Box):
    box.beat(disk(ROOT_DISK, 80))

    assert "could not read" in message(box.beat(DF_FAILS="1"))


def test_another_problem_takes_the_disk_warning_with_it_the_same_day(box: Box):
    full = disk(ROOT_DISK, 80)
    box.beat(full)
    box.backup(age_hours=1000)

    sent = message(box.beat(full))

    assert "disk / is 80% full" in sent
    assert "backups not succeeding" in sent


def test_disks_that_cannot_be_read_are_an_alert(box: Box):
    sent = message(box.beat(DF_FAILS="1"))

    assert sent == "could not read how full the disks are"
