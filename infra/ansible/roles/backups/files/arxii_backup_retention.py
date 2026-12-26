#!/usr/bin/env python3
"""Sort the database dumps into daily, weekly and monthly copies (#3152).

Managed by Ansible (backups). Installed as /usr/local/sbin/arxii-backup-retention
and run by the Linode backup job and the R2 offsite job, four times a day.

``place`` runs before an upload and says where the dump goes. The first dump of
a UTC day goes to ``db/arxii-<UTC timestamp>.sql.gz``, so ``db/`` holds one dump
a day. Every later dump of that day goes to ``recent/`` (#2236), which is there
to lose hours of play instead of a day, and is kept for three days only.

``sync`` runs after the upload. It copies the earliest ``db/`` dump of each month to
``monthly/<YYYY-MM>/<same file name>`` and the earliest dump of each recent ISO
week to ``weekly/<GGGG>-W<VV>/<same file name>``. The bucket's lifecycle rules,
not this script, expire ``recent/`` after 3 days, ``db/`` after 14 days and
``weekly/`` after 56 days; ``monthly/`` never expires.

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

DAILY_PREFIX = "db/"
RECENT_PREFIX = "recent/"
WEEKLY_PREFIX = "weekly/"
MONTHLY_PREFIX = "monthly/"
# A weekly copy is made only for dumps this recent; the weekly lifecycle rule
# expires a weekly copy after the same number of days.
WEEKLY_WINDOW_DAYS = 56
# The newest dump must be younger than this, or the job fails (and alerts). The
# dumps are six hours apart; the heartbeat uses the same limit
# (offbox_backup_stamp_max_age_hours, pinned equal by acceptance.sh).
MAX_NEWEST_AGE_HOURS = 9

# The bucket's rule deletes a recent/ dump after 3 days, and a store may take a day
# or two more. One this old means the rule is missing or does not work.
RECENT_OVERDUE_DAYS = 7

DUMP_NAME = re.compile(r"^arxii-(\d{8}T\d{6}Z)\.sql\.gz$")
WEEK_FOLDER = re.compile(r"^\d{4}-W\d{2}$")
# A monthly copy at least this old has outlived its db/ source and that
# source's old Linode version (14 + 30 days), so reading it back proves the
# copy stands on its own.
SOURCE_GONE_DAYS = 45
VERDICT_SAFE = "safe to switch on expiry"
VERDICT_NOT_SAFE = "NOT SAFE to switch on expiry"
RUN_START = "run start"
# Prefixes an expiry rule may name; anything else on a delete rule is refused.
EXPIRING_PREFIXES = (DAILY_PREFIX, RECENT_PREFIX, WEEKLY_PREFIX)
CA_BUNDLE = "/etc/ssl/certs/ca-certificates.crt"
SYNC_COMMAND = "sync"
CHECK_COMMAND = "check"
PLACE_COMMAND = "place"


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
    try:
        return datetime.strptime(match.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    except ValueError:  # the right shape but an impossible date
        return None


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


def _dumps_under(objects: Iterable[StoredObject], prefix: str) -> list[_Dump]:
    dumps = []
    for obj in objects:
        if not obj.key.startswith(prefix):
            continue
        file_name = obj.key[len(prefix) :]
        if "/" in file_name:
            continue
        moment = dump_time(file_name)
        if moment is None:
            continue
        dumps.append(_Dump(obj.key, file_name, moment, obj.size))
    return dumps


def _daily_dumps(objects: Iterable[StoredObject]) -> list[_Dump]:
    return _dumps_under(objects, DAILY_PREFIX)


def dump_prefix(objects: Iterable[StoredObject], file_name: str) -> str:
    """Where a new dump goes: ``db/`` for the first of its UTC day, else ``recent/``.

    An empty dump does not count as the day's dump, so the next good one becomes
    it. Placing the same file twice gives the same answer.
    """
    moment = dump_time(file_name)
    if moment is None:
        msg = f"{file_name!r} is not a dump's file name"
        raise RuntimeError(msg)
    for dump in _daily_dumps(objects):
        if dump.size > 0 and dump.moment.date() == moment.date() and dump.moment < moment:
            return RECENT_PREFIX
    return DAILY_PREFIX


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
    newest = max(dumps + _dumps_under(objects, RECENT_PREFIX), key=lambda d: d.moment)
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


def overdue_recent_problems(objects: Iterable[StoredObject], now: datetime) -> list[str]:
    """A problem when recent/ holds dumps its lifecycle rule should have deleted.

    This script never deletes them. The rule is always on (#2236), so old dumps here
    mean the deploy could not set it, and three full dumps a day are adding up.
    """
    limit = now - timedelta(days=RECENT_OVERDUE_DAYS)
    overdue = [d for d in _dumps_under(objects, RECENT_PREFIX) if d.moment < limit]
    if not overdue:
        return []
    oldest = min(overdue, key=lambda d: d.moment)
    problem = (
        f"{RECENT_PREFIX} holds {len(overdue)} dump(s) older than {RECENT_OVERDUE_DAYS} days "
        f"(oldest {oldest.key}); the bucket's rule for {RECENT_PREFIX} is missing or not "
        "working, see the deploy log"
    )
    return [problem]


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


def unrecognised_keys(objects: Iterable[StoredObject]) -> list[str]:
    """Keys an expiry rule would delete that are neither a dump nor a kept copy.

    The planner keeps copies only of ``db/arxii-<ts>.sql.gz``. Anything else
    under ``db/``, ``recent/`` or ``weekly/`` (a hand-made dump, a subfolder) has no kept
    copy, and the lifecycle rule would delete it all the same.
    """
    found = []
    for obj in objects:
        if obj.key.startswith((DAILY_PREFIX, RECENT_PREFIX)):
            _, _, rest = obj.key.partition("/")
            if "/" in rest or dump_time(rest) is None:
                found.append(obj.key)
        elif obj.key.startswith(WEEKLY_PREFIX):
            period, _, file_name = obj.key[len(WEEKLY_PREFIX) :].partition("/")
            moment = dump_time(file_name) if "/" not in file_name else None
            if not WEEK_FOLDER.match(period) or moment is None or week_period(moment) != period:
                found.append(obj.key)
    return sorted(found)


def switch_on_problems(objects: Iterable[StoredObject], now: datetime) -> list[str]:
    """Everything that makes switching on expiry unsafe for this bucket today."""
    objects = list(objects)
    the_plan = plan(objects, now)
    problems = list(the_plan.problems)
    problems += [f"copy still to make: {c.destination}" for c in the_plan.copies]
    problems += [f"monthly/{m}/ holds no complete copy" for m in missing_months(objects, now)]
    problems += freshness_problems(objects, now)
    problems += overdue_recent_problems(objects, now)
    problems += [
        f"{key} is not a dump the planner keeps; an expiry rule would delete it"
        for key in unrecognised_keys(objects)
    ]
    return list(dict.fromkeys(problems))


def monthly_copy_to_test(objects: Iterable[StoredObject], now: datetime) -> StoredObject | None:
    """The monthly copy to read back: the newest one whose source is long gone."""
    # Only files named like a dump are kept copies; anything else in a monthly
    # folder (a note, a placeholder) is not what a restore would use.
    dated = [
        (o, moment)
        for o in objects
        if o.key.startswith(MONTHLY_PREFIX)
        and o.size > 0
        and (moment := dump_time(o.key.rsplit("/", 1)[-1])) is not None
    ]
    if not dated:
        return None
    cutoff = now - timedelta(days=SOURCE_GONE_DAYS)
    old = [o for o, moment in dated if moment < cutoff]
    return max(old or [o for o, _ in dated], key=lambda o: o.key)


# S3 lifecycle JSON field names (the legacy top-level Prefix, which the Linode
# provider sends, and the newer Filter forms).
RULE_PREFIX = "Prefix"
RULE_FILTER = "Filter"
RULE_AND = "And"


def _rule_prefix(rule: dict) -> str:
    """The prefix a rule applies to; "" (the whole bucket) when it names none."""
    if RULE_PREFIX in rule:
        return rule[RULE_PREFIX] or ""
    filt = rule.get(RULE_FILTER) or {}
    if RULE_PREFIX in filt:
        return filt[RULE_PREFIX] or ""
    return (filt.get(RULE_AND) or {}).get(RULE_PREFIX) or ""


def lifecycle_problems(rules: list[dict]) -> list[str]:
    """Rules that delete or move objects outside db/, recent/ and weekly/."""
    problems = []
    for rule in rules:
        deletes = any(
            key in rule
            for key in (
                "Expiration",
                "NoncurrentVersionExpiration",
                "Transitions",
                "NoncurrentVersionTransitions",
            )
        )
        prefix = _rule_prefix(rule)
        if deletes and prefix not in EXPIRING_PREFIXES:
            problems.append(
                f"lifecycle rule {rule.get('ID', '?')!r} deletes or moves objects under "
                f"{prefix!r}, which is not db/, recent/ or weekly/"
            )
    return problems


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
        for prefix in (DAILY_PREFIX, RECENT_PREFIX, WEEKLY_PREFIX, MONTHLY_PREFIX):
            objects += self.list_prefix(prefix)
        return objects

    def copy(self, item: Copy) -> None:
        # Server-side copy, as one CopyObject request with no tagging directive.
        # `aws s3 cp` cannot be used on R2 (#5572): version 2 of the CLI either
        # copies object tags, which R2 does not have, or with `--copy-props none`
        # sends `x-amz-tagging-directive: REPLACE`, which R2 refuses. `s3api
        # copy-object` sends neither, in both versions of the CLI. One CopyObject
        # request handles a source of up to 5 GB; a larger dump fails here, the
        # run reports NOT SAFE, and the copy then has to be made in parts.
        result = self._run(
            [
                "s3api",
                "copy-object",
                "--bucket",
                self.bucket,
                "--key",
                item.destination,
                "--copy-source",
                f"{self.bucket}/{item.source}",
            ]
        )
        if result.returncode != 0:
            stderr = result.stderr.decode(errors="replace").strip()
            msg = f"copy {item.source} -> {item.destination} failed: {stderr}"
            raise RuntimeError(msg)

    def gzip_test(self, key: str) -> bool:
        """Stream ``key`` through gzip -t without writing it to disk."""
        with subprocess.Popen(
            [*self.base, "s3", "cp", "--only-show-errors", f"s3://{self.bucket}/{key}", "-"],
            env=self.env,
            stdout=subprocess.PIPE,
        ) as reader:
            test = subprocess.run(["gzip", "-t"], stdin=reader.stdout, check=False)
            if reader.stdout is not None:
                reader.stdout.close()
            reader.wait()
        return reader.returncode == 0 and test.returncode == 0

    def lifecycle_rules(self) -> list[dict] | None:
        """The bucket's lifecycle rules, [] when it has none, None if unreadable."""
        result = self._run(
            [
                "s3api",
                "get-bucket-lifecycle-configuration",
                "--bucket",
                self.bucket,
                "--output",
                "json",
            ]
        )
        if result.returncode != 0:
            if b"NoSuchLifecycleConfiguration" in result.stderr:
                return []
            return None
        return json.loads(result.stdout or b"{}").get("Rules", [])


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


def _report_rules(bucket: Bucket) -> list[str]:
    rules = bucket.lifecycle_rules()
    if rules is None:
        _say("could not read the lifecycle rules with this key (not counted as a problem)")
        return []
    if not rules:
        _say("lifecycle rules: none")
    for rule in rules:
        _say(f"lifecycle rule {rule.get('ID', '?')!r} on prefix {_rule_prefix(rule)!r}")
    return lifecycle_problems(rules)


def _report_monthly_test(
    bucket: Bucket,
    objects: list[StoredObject],
    now: datetime,
    *,
    always: bool,
    state_dir: str | None = None,
) -> list[str]:
    """Read monthly copies back through gzip -t.

    A failure is remembered in ``state_dir`` and that copy is read again on
    every later run until it passes, so one bad run cannot be followed by a
    clean "ok" while the bad copy is still in the bucket.
    """
    marker = Path(state_dir) / f"readback-failed-{bucket.bucket}" if state_dir else None
    remembered = marker.read_text().strip() if marker is not None and marker.exists() else ""
    keys: list[str] = []
    target = monthly_copy_to_test(objects, now)
    if target is not None and (always or remembered):
        keys.append(target.key)
    present = {o.key for o in objects}
    if remembered and remembered in present and remembered not in keys:
        keys.append(remembered)
    failed = []
    for key in keys:
        if bucket.gzip_test(key):
            _say(f"{key} passes gzip -t")
        else:
            failed.append(key)
    if marker is not None:
        if failed:
            marker.write_text(failed[0] + "\n")
        elif remembered:
            marker.unlink(missing_ok=True)
    return [f"{key} fails gzip -t" for key in failed]


def _say_verdict(bucket_name: str, problems: list[str]) -> None:
    for problem in problems:
        _say(f"not yet safe: {problem}")
    if problems:
        _say(f"{bucket_name}: {VERDICT_NOT_SAFE}")
    else:
        _say(f"{bucket_name}: every month and week is kept; {VERDICT_SAFE}")


def run_place(args: argparse.Namespace) -> int:
    """Print the prefix for the dump named ``--file``. Changes nothing.

    The job reads stdout, so a failure goes to stderr, where the journal shows it.
    """
    try:
        prefix = dump_prefix(_bucket_from_args(args).list_prefix(DAILY_PREFIX), args.file)
    except RuntimeError as exc:
        print(f"arxii-backup-retention: place FAILED: {exc}", file=sys.stderr)
        return 1
    print(prefix)
    return 0


def run_sync(args: argparse.Namespace) -> int:
    """After each dump: make the missing copies, then check the newest dump is kept."""
    _say(RUN_START)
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
    # Fails the run, so the retention stamp goes stale and the heartbeat alerts.
    problems += overdue_recent_problems(after, now)
    # Read one monthly copy back on any run that made copies (so at least once
    # a week), and on every run while an earlier read-back is still failing.
    problems += _report_monthly_test(
        bucket, after, now, always=bool(the_plan.copies), state_dir=args.state_dir
    )
    # A rule that deletes outside db/, recent/ and weekly/ fails the run, so the
    # retention stamp goes stale and the heartbeat alerts.
    problems += _report_rules(bucket)
    for problem in problems:
        _say(f"PROBLEM: {problem}")
    # The same verdict the check command gives, logged on every run, so the R2
    # bucket can be judged from this job's journal without an R2 read key.
    verdict = list(dict.fromkeys(problems + switch_on_problems(after, now)))
    _say_verdict(args.bucket, verdict)
    if problems:
        return 1
    _say(f"ok: {len(the_plan.copies)} copies made, newest dump fresh and kept")
    return 0


def run_check(args: argparse.Namespace) -> int:
    """Operator check before an expiry rule is switched on. Changes nothing."""
    bucket = _bucket_from_args(args)
    now = datetime.now(UTC)
    objects = bucket.list_all()
    monthly = sorted((o for o in objects if o.key.startswith(MONTHLY_PREFIX)), key=lambda o: o.key)
    weekly = [o for o in objects if o.key.startswith(WEEKLY_PREFIX)]
    daily = [o for o in objects if o.key.startswith(DAILY_PREFIX)]
    recent = [o for o in objects if o.key.startswith(RECENT_PREFIX)]
    _say(
        f"bucket {args.bucket}: {len(daily)} daily, {len(recent)} recent, "
        f"{len(weekly)} weekly, {len(monthly)} monthly"
    )
    for obj in monthly:
        _say(f"  {obj.key} {obj.size} bytes")
    problems = switch_on_problems(objects, now)
    problems += _report_monthly_test(bucket, objects, now, always=True)
    problems += _report_rules(bucket)
    _say_verdict(args.bucket, problems)
    return 1 if problems else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=(SYNC_COMMAND, CHECK_COMMAND, PLACE_COMMAND))
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--region", default=None)
    parser.add_argument("--access-key-env", required=True)
    parser.add_argument("--secret-key-env", required=True)
    parser.add_argument(
        "--state-dir",
        default=None,
        help="where sync remembers a failed read-back between runs",
    )
    parser.add_argument("--file", default=None, help="place: the new dump's file name")
    args = parser.parse_args(argv)
    if args.command == PLACE_COMMAND and not args.file:
        parser.error("place needs --file")
    try:
        if args.command == PLACE_COMMAND:
            return run_place(args)
        if args.command == SYNC_COMMAND:
            return run_sync(args)
        return run_check(args)
    except RuntimeError as exc:
        # Printed with the prefix, so the journal reader sees the failure
        # rather than an older run's verdict.
        _say(f"FAILED: {exc}")
        _say(f"{args.bucket}: {VERDICT_NOT_SAFE}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
