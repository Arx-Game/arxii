#!/usr/bin/env python3
"""Keep a weekly and a monthly copy of the nightly database dump (#3152).

Managed by Ansible (backups). Installed as /usr/local/sbin/arxii-backup-retention
and run at the end of the nightly Linode backup job and the R2 offsite job.

The nightly job writes every dump to ``db/arxii-<UTC timestamp>.sql.gz``. This
script copies the earliest dump of each month to
``monthly/<YYYY-MM>/<same file name>`` and the earliest dump of each recent ISO
week to ``weekly/<GGGG>-W<VV>/<same file name>``. The bucket's lifecycle rules,
not this script, expire ``db/`` after 14 days and ``weekly/`` after 56 days;
``monthly/`` never expires.

Safety rules this script keeps, which the acceptance checks also assert:

- It only ever ADDS objects. It never deletes, and it never writes to a key
  that already exists: a period whose copy looks wrong is reported and the job
  fails, so a person looks at it.
- A failed listing raises. It is never read as an empty prefix, because an
  empty prefix means "nothing copied yet".
- The period of a dump comes from the UTC timestamp in its file name, never
  from the upload time.

Python 3.12 (the box's system python3), standard library only.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

DAILY_PREFIX = "db/"
WEEKLY_PREFIX = "weekly/"
MONTHLY_PREFIX = "monthly/"
# A weekly copy is made only for dumps this recent; the weekly lifecycle rule
# expires a weekly copy after the same number of days.
WEEKLY_WINDOW_DAYS = 56
# The newest dump must be younger than this, or the job fails (and alerts).
MAX_NEWEST_AGE_HOURS = 36

DUMP_NAME = re.compile(r"^arxii-(\d{8}T\d{6}Z)\.sql\.gz$")
CA_BUNDLE = "/etc/ssl/certs/ca-certificates.crt"
SYNC_COMMAND = "sync"
CHECK_COMMAND = "check"


@dataclass(frozen=True)
class StoredObject:
    """One object in the bucket: its full key and its size in bytes."""

    key: str
    size: int


@dataclass(frozen=True)
class Copy:
    """A server-side copy the planner wants made."""

    source: str
    destination: str
    size: int


@dataclass(frozen=True)
class Plan:
    """What one run should do: copies to make, and periods a person must look at."""

    copies: tuple[Copy, ...]
    problems: tuple[str, ...]


def dump_time(file_name: str) -> datetime | None:
    """The UTC time in a dump's file name, or None if the name is not a dump's."""
    match = DUMP_NAME.match(file_name)
    if match is None:
        return None
    return datetime.strptime(match.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)


def month_period(moment: datetime) -> str:
    return f"{moment:%Y-%m}"


def week_period(moment: datetime) -> str:
    # ISO week year: 2026-12-31 can be week 1 of 2027, and it belongs there.
    iso_year, iso_week, _ = moment.isocalendar()
    return f"{iso_year}-W{iso_week:02d}"


@dataclass(frozen=True)
class _Dump:
    key: str
    file_name: str
    moment: datetime
    size: int


def _daily_dumps(objects: Iterable[StoredObject]) -> list[_Dump]:
    dumps = []
    for obj in objects:
        if not obj.key.startswith(DAILY_PREFIX):
            continue
        file_name = obj.key[len(DAILY_PREFIX) :]
        if "/" in file_name:
            continue
        moment = dump_time(file_name)
        if moment is None:
            continue
        dumps.append(_Dump(obj.key, file_name, moment, obj.size))
    return dumps


def _tier_objects(objects: Iterable[StoredObject], prefix: str) -> dict[str, dict[str, int]]:
    """Map each period folder under ``prefix`` to {file name: size}."""
    folders: dict[str, dict[str, int]] = {}
    for obj in objects:
        if not obj.key.startswith(prefix):
            continue
        rest = obj.key[len(prefix) :]
        period, _, file_name = rest.partition("/")
        if not period or not file_name or "/" in file_name:
            continue
        folders.setdefault(period, {})[file_name] = obj.size
    return folders


def _covers(
    period: str,
    files: dict[str, int],
    period_of: Callable[[datetime], str],
    daily_sizes: dict[str, int],
) -> bool:
    """True when the folder holds a real, complete dump from its own period."""
    for file_name, size in files.items():
        moment = dump_time(file_name)
        if moment is None or size <= 0 or period_of(moment) != period:
            continue
        source_size = daily_sizes.get(file_name)
        if source_size is not None and source_size != size:
            continue
        return True
    return False


def _plan_tier(
    dumps: Sequence[_Dump],
    folders: dict[str, dict[str, int]],
    prefix: str,
    period_of: Callable[[datetime], str],
    daily_sizes: dict[str, int],
) -> tuple[list[Copy], list[str]]:
    copies: list[Copy] = []
    problems: list[str] = []
    by_period: dict[str, list[_Dump]] = {}
    for dump in dumps:
        by_period.setdefault(period_of(dump.moment), []).append(dump)
    for period in sorted(by_period):
        files = folders.get(period, {})
        if _covers(period, files, period_of, daily_sizes):
            continue
        candidates = sorted((d for d in by_period[period] if d.size > 0), key=lambda d: d.moment)
        if not candidates:
            problems.append(f"{prefix}{period}/: every dump in this period is empty")
            continue
        earliest = candidates[0]
        if earliest.file_name in files:
            problems.append(
                f"{prefix}{period}/{earliest.file_name} exists but does not match its source "
                f"({files[earliest.file_name]} bytes, source {earliest.size} bytes); "
                "not overwriting it"
            )
            continue
        copies.append(
            Copy(
                source=earliest.key,
                destination=f"{prefix}{period}/{earliest.file_name}",
                size=earliest.size,
            )
        )
    return copies, problems


def plan(objects: Iterable[StoredObject], now: datetime) -> Plan:
    """Decide which weekly and monthly copies are missing. Pure: no I/O."""
    objects = list(objects)
    dumps = _daily_dumps(objects)
    daily_sizes = {d.file_name: d.size for d in dumps}
    monthly_copies, monthly_problems = _plan_tier(
        dumps,
        _tier_objects(objects, MONTHLY_PREFIX),
        MONTHLY_PREFIX,
        month_period,
        daily_sizes,
    )
    window_start = now - timedelta(days=WEEKLY_WINDOW_DAYS)
    recent = [d for d in dumps if d.moment >= window_start]
    weekly_copies, weekly_problems = _plan_tier(
        recent,
        _tier_objects(objects, WEEKLY_PREFIX),
        WEEKLY_PREFIX,
        week_period,
        daily_sizes,
    )
    return Plan(
        copies=tuple(monthly_copies + weekly_copies),
        problems=tuple(monthly_problems + weekly_problems),
    )


def freshness_problems(objects: Iterable[StoredObject], now: datetime) -> list[str]:
    """Problems with the newest dump: missing, stale, empty, or not yet kept."""
    objects = list(objects)
    dumps = _daily_dumps(objects)
    if not dumps:
        return [f"no dump under {DAILY_PREFIX}"]
    newest = max(dumps, key=lambda d: d.moment)
    problems = []
    if now - newest.moment > timedelta(hours=MAX_NEWEST_AGE_HOURS):
        problems.append(f"newest dump {newest.key} is older than {MAX_NEWEST_AGE_HOURS} hours")
    if newest.size <= 0:
        problems.append(f"newest dump {newest.key} is empty")
    daily_sizes = {d.file_name: d.size for d in dumps}
    for prefix, period_of in ((MONTHLY_PREFIX, month_period), (WEEKLY_PREFIX, week_period)):
        period = period_of(newest.moment)
        files = _tier_objects(objects, prefix).get(period, {})
        if not _covers(period, files, period_of, daily_sizes):
            problems.append(f"{prefix}{period}/ holds no complete copy")
    return problems


def missing_months(objects: Iterable[StoredObject], now: datetime) -> list[str]:
    """Months from the first kept dump to now that have no complete monthly copy."""
    objects = list(objects)
    dumps = _daily_dumps(objects)
    daily_sizes = {d.file_name: d.size for d in dumps}
    monthly = _tier_objects(objects, MONTHLY_PREFIX)
    covered_months = [
        period
        for period, files in monthly.items()
        if _covers(period, files, month_period, daily_sizes)
    ]
    starts = [d.moment for d in dumps]
    starts += [datetime.strptime(m, "%Y-%m").replace(tzinfo=UTC) for m in covered_months]
    if not starts:
        return []
    cursor = min(starts).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    missing = []
    while cursor <= now:
        period = month_period(cursor)
        if period not in covered_months:
            missing.append(period)
        cursor = (cursor + timedelta(days=32)).replace(day=1)
    return missing


# --- I/O ------------------------------------------------------------------


class Bucket:
    """The aws CLI pointed at one bucket with one credential pair."""

    def __init__(self, endpoint: str, bucket: str, region: str | None, env: dict[str, str]):
        self.bucket = bucket
        aws = ["aws"] if shutil.which("aws") else ["uvx", "--from", "awscli", "aws"]
        self.base = [*aws, "--endpoint-url", endpoint]
        if Path(CA_BUNDLE).exists():
            self.base += ["--ca-bundle", CA_BUNDLE]
        if region:
            self.base += ["--region", region]
        self.env = env
        # AWS CLI v2 copies object tags by default, which R2 does not support,
        # so v2 is told not to. v1 (the uvx fallback) never copies tags and
        # rejects the flag.
        version = self._run(["--version"])
        out = (version.stdout + version.stderr).decode(errors="replace")
        self.copy_flags = ["--copy-props", "none"] if out.startswith("aws-cli/2") else []

    def _run(self, args: list[str]) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            self.base + args,
            env=self.env,
            capture_output=True,
            check=False,
        )

    def list_prefix(self, prefix: str) -> list[StoredObject]:
        """Every object under ``prefix``. Raises on any listing failure."""
        found: list[StoredObject] = []
        token: str | None = None
        while True:
            args = [
                "s3api",
                "list-objects-v2",
                "--bucket",
                self.bucket,
                "--prefix",
                prefix,
                "--output",
                "json",
            ]
            if token:
                args += ["--continuation-token", token]
            result = self._run(args)
            if result.returncode != 0:
                stderr = result.stderr.decode(errors="replace").strip()
                msg = f"listing s3://{self.bucket}/{prefix} failed: {stderr}"
                raise RuntimeError(msg)
            payload = json.loads(result.stdout or b"{}")
            found.extend(
                StoredObject(item["Key"], int(item["Size"])) for item in payload.get("Contents", [])
            )
            token = payload.get("NextContinuationToken")
            if not payload.get("IsTruncated") or not token:
                return found

    def list_all(self) -> list[StoredObject]:
        objects: list[StoredObject] = []
        for prefix in (DAILY_PREFIX, WEEKLY_PREFIX, MONTHLY_PREFIX):
            objects += self.list_prefix(prefix)
        return objects

    def copy(self, item: Copy) -> None:
        # Server-side copy. --copy-props none: R2 does not support object
        # tags, and copying them would fail a multipart copy of a large dump.
        result = self._run(
            [
                "s3",
                "cp",
                "--only-show-errors",
                *self.copy_flags,
                f"s3://{self.bucket}/{item.source}",
                f"s3://{self.bucket}/{item.destination}",
            ]
        )
        if result.returncode != 0:
            stderr = result.stderr.decode(errors="replace").strip()
            msg = f"copy {item.source} -> {item.destination} failed: {stderr}"
            raise RuntimeError(msg)

    def download(self, key: str, destination: Path) -> None:
        result = self._run(
            ["s3", "cp", "--only-show-errors", f"s3://{self.bucket}/{key}", str(destination)]
        )
        if result.returncode != 0:
            stderr = result.stderr.decode(errors="replace").strip()
            msg = f"download {key} failed: {stderr}"
            raise RuntimeError(msg)


def _bucket_from_args(args: argparse.Namespace) -> Bucket:
    env = dict(os.environ)
    try:
        env["AWS_ACCESS_KEY_ID"] = os.environ[args.access_key_env]
        env["AWS_SECRET_ACCESS_KEY"] = os.environ[args.secret_key_env]
    except KeyError as exc:
        msg = f"credential variable {exc.args[0]} is not set"
        raise SystemExit(msg) from exc
    return Bucket(args.endpoint, args.bucket, args.region, env)


def _say(message: str) -> None:
    print(f"arxii-backup-retention: {message}", flush=True)


def run_sync(args: argparse.Namespace) -> int:
    bucket = _bucket_from_args(args)
    now = datetime.now(UTC)
    the_plan = plan(bucket.list_all(), now)
    for item in the_plan.copies:
        _say(f"copy {item.source} -> {item.destination}")
        bucket.copy(item)
    after = bucket.list_all()
    sizes = {o.key: o.size for o in after}
    problems = list(the_plan.problems)
    problems.extend(
        f"{item.destination} did not land at {item.size} bytes"
        for item in the_plan.copies
        if sizes.get(item.destination) != item.size
    )
    problems += freshness_problems(after, now)
    for problem in problems:
        _say(f"PROBLEM: {problem}")
    # The same verdict the check command gives, logged every night, so the R2
    # bucket can be judged from this job's journal without an R2 read key.
    # A missing month does not fail tonight's run: it is history, not tonight.
    _say_verdict(args.bucket, missing_months(after, now))
    if problems:
        return 1
    _say(f"ok: {len(the_plan.copies)} copies made, newest dump fresh and kept")
    return 0


def _say_verdict(bucket_name: str, missing: list[str]) -> None:
    if missing:
        _say(f"{bucket_name}: months with no complete monthly copy: {', '.join(missing)}")
        _say(f"{bucket_name}: NOT SAFE to switch on expiry")
    else:
        _say(f"{bucket_name}: every month is kept; safe to switch on expiry")


def run_check(args: argparse.Namespace) -> int:
    """Operator check before an expiry rule is switched on. Changes nothing."""
    bucket = _bucket_from_args(args)
    now = datetime.now(UTC)
    objects = bucket.list_all()
    problems = list(plan(objects, now).problems)
    missing = missing_months(objects, now)
    problems += [f"monthly/{m}/ holds no complete copy" for m in missing]
    problems += freshness_problems(objects, now)
    monthly = sorted((o for o in objects if o.key.startswith(MONTHLY_PREFIX)), key=lambda o: o.key)
    weekly = [o for o in objects if o.key.startswith(WEEKLY_PREFIX)]
    daily = [o for o in objects if o.key.startswith(DAILY_PREFIX)]
    _say(f"bucket {args.bucket}: {len(daily)} daily, {len(weekly)} weekly, {len(monthly)} monthly")
    for obj in monthly:
        _say(f"  {obj.key} {obj.size} bytes")
    if monthly:
        newest_monthly = max(monthly, key=lambda o: o.key)
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "monthly.sql.gz"
            bucket.download(newest_monthly.key, local)
            test = subprocess.run(["gzip", "-t", str(local)], check=False)
            if test.returncode != 0:
                problems.append(f"{newest_monthly.key} fails gzip -t")
            else:
                _say(f"  {newest_monthly.key} passes gzip -t")
    for problem in dict.fromkeys(problems):
        _say(f"PROBLEM: {problem}")
    if problems:
        _say(f"{args.bucket}: NOT SAFE to switch on expiry")
        return 1
    _say_verdict(args.bucket, [])
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=(SYNC_COMMAND, CHECK_COMMAND))
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--region", default=None)
    parser.add_argument("--access-key-env", required=True)
    parser.add_argument("--secret-key-env", required=True)
    args = parser.parse_args(argv)
    if args.command == SYNC_COMMAND:
        return run_sync(args)
    return run_check(args)


if __name__ == "__main__":
    sys.exit(main())
