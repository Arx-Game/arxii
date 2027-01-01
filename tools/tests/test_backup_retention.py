"""The backup copy planner keeps one dump per month and per recent week (#3152).

The rules come from the spec on #3152: the earliest dump of every month is kept
under ``monthly/`` and the earliest dump of every ISO week in the last 56 days
under ``weekly/``; the planner only ever adds objects, never writes to a key
that exists, and counts a period as kept only when its folder holds a complete
dump from that period.

#2236 adds dumps through the day: four a day must leave the same daily, weekly and
monthly copies as one a day did, and the extra dumps must stay few.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
import importlib.util
import json
from pathlib import Path
import sys
from unittest.mock import Mock

from hypothesis import given, settings, strategies as st

_INFRA = Path(__file__).resolve().parents[2] / "infra"
_SOURCE = _INFRA / "ansible/roles/backups/files/arxii_backup_retention.py"
_spec = importlib.util.spec_from_file_location("arxii_backup_retention", _SOURCE)
retention = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = retention  # dataclasses look their module up here
_spec.loader.exec_module(retention)

StoredObject = retention.StoredObject

NOW = datetime(2027, 1, 10, 4, 0, tzinfo=UTC)
EARLIEST = NOW - timedelta(days=400)


def dump_key(moment: datetime) -> str:
    return f"db/arxii-{moment:%Y%m%dT%H%M%SZ}.sql.gz"


moments = st.datetimes(
    min_value=EARLIEST.replace(tzinfo=None),
    max_value=NOW.replace(tzinfo=None),
).map(lambda m: m.replace(microsecond=0, tzinfo=UTC))

dumps = st.lists(
    st.tuples(moments, st.integers(min_value=0, max_value=5_000)),
    min_size=1,
    max_size=60,
    unique_by=lambda pair: pair[0],
).map(lambda pairs: [StoredObject(dump_key(m), size) for m, size in pairs])


def apply(objects: list[StoredObject], the_plan) -> list[StoredObject]:
    return objects + [StoredObject(c.destination, c.size) for c in the_plan.copies]


def _always(_moment: datetime) -> bool:
    return True


def period_dumps(objects, period_of, keep=_always):
    grouped: dict[str, list[tuple[datetime, StoredObject]]] = {}
    for obj in objects:
        moment = retention.dump_time(obj.key.removeprefix("db/"))
        if moment is not None and obj.size > 0 and keep(moment):
            grouped.setdefault(period_of(moment), []).append((moment, obj))
    return grouped


@settings(max_examples=300, deadline=None)
@given(dumps)
def test_one_run_keeps_the_earliest_dump_of_every_month_and_recent_week(objects):
    the_plan = retention.plan(objects, NOW)
    planned = {c.destination: c for c in the_plan.copies}

    for prefix, period_of, keep in (
        ("monthly/", retention.month_period, _always),
        (
            "weekly/",
            retention.week_period,
            lambda m: m >= NOW - timedelta(days=retention.WEEKLY_WINDOW_DAYS),
        ),
    ):
        for period, members in period_dumps(objects, period_of, keep).items():
            _, earliest = min(members, key=lambda pair: pair[0])
            file_name = earliest.key.removeprefix("db/")
            copy = planned[f"{prefix}{period}/{file_name}"]
            assert copy.source == earliest.key
            assert copy.size == earliest.size

    assert retention.plan(apply(objects, the_plan), NOW).copies == ()


@settings(max_examples=300, deadline=None)
@given(dumps)
def test_the_planner_only_adds_new_keys_under_weekly_and_monthly(objects):
    the_plan = retention.plan(objects, NOW)
    existing = {o.key for o in objects}
    for copy in the_plan.copies:
        assert copy.source.startswith("db/")
        assert copy.destination.startswith(("weekly/", "monthly/"))
        assert copy.destination not in existing
        assert copy.destination.rsplit("/", 1)[1] == copy.source.rsplit("/", 1)[1]


@settings(max_examples=200, deadline=None)
@given(dumps, st.sampled_from(["", "junk.txt", "arxii-20000101T000000Z.sql.gz"]))
def test_an_empty_or_foreign_file_never_counts_as_a_kept_month(objects, placeholder):
    months = period_dumps(objects, retention.month_period)
    if not months:
        return
    month = sorted(months)[0]
    key = f"monthly/{month}/" + (placeholder or "placeholder")
    with_placeholder = [*objects, StoredObject(key, 0 if not placeholder else 10)]
    the_plan = retention.plan(with_placeholder, NOW)
    planned = {c.destination.rsplit("/", 1)[0] for c in the_plan.copies}
    assert f"monthly/{month}" in planned


def test_a_copy_that_does_not_match_its_source_is_reported_and_never_overwritten():
    moment = datetime(2026, 11, 3, 3, 30, tzinfo=UTC)
    source = dump_key(moment)
    bad = f"monthly/2026-11/{source.removeprefix('db/')}"
    objects = [StoredObject(source, 1000), StoredObject(bad, 400)]

    the_plan = retention.plan(objects, NOW)

    assert all(c.destination != bad for c in the_plan.copies)
    assert any("2026-11" in p and "not overwriting" in p for p in the_plan.problems)


def test_a_late_december_dump_is_kept_in_the_next_years_first_iso_week():
    moment = datetime(2025, 12, 29, 3, 30, tzinfo=UTC)

    assert retention.week_period(moment) == "2026-W01"
    assert retention.month_period(moment) == "2025-12"


def test_a_stale_newest_dump_is_a_problem():
    old = NOW - timedelta(hours=retention.MAX_NEWEST_AGE_HOURS + 1)
    objects = [StoredObject(dump_key(old), 1000)]
    objects = apply(objects, retention.plan(objects, NOW))

    problems = retention.freshness_problems(objects, NOW)

    assert any("older than" in problem for problem in problems)


def test_a_month_with_no_kept_copy_is_listed_as_missing():
    objects = [
        StoredObject(dump_key(datetime(2026, 10, 2, 3, 30, tzinfo=UTC)), 1000),
        StoredObject(dump_key(datetime(2027, 1, 9, 3, 30, tzinfo=UTC)), 1000),
    ]
    objects = apply(objects, retention.plan(objects, NOW))

    assert retention.missing_months(objects, NOW) == ["2026-11", "2026-12"]


# Keys a person or a bug could leave under the expiring prefixes: none of them
# is a dump the planner keeps a copy of.
foreign_keys = st.lists(
    st.sampled_from(
        [
            "db/manual-before-big-migration.sql.gz",
            "db/2025/arxii-20250601T033000Z.sql.gz",
            "db/arxii-20261399T033000Z.sql.gz",
            "recent/before-the-big-change.sql.gz",
            "weekly/keep-this-forever.sql.gz",
            "weekly/2026-W49/notes.txt",
            "weekly/2026-W01/arxii-20260601T033000Z.sql.gz",
        ]
    ),
    max_size=3,
    unique=True,
).map(lambda keys: [StoredObject(k, 10) for k in keys])


@settings(max_examples=300, deadline=None)
@given(dumps, foreign_keys, st.sampled_from(["none", "all", "monthly-and-newest-week"]))
def test_safe_to_switch_on_means_every_expiring_object_has_its_kept_copy(
    objects, foreign, copies_made
):
    """The spec's switch-on gate: nothing an expiry rule can delete lacks a kept copy.

    "Safe" must imply that every object under db/ or weekly/ is a dump the
    planner recognises, that no copy is still waiting to be made, and that
    every month with a dump has a complete monthly copy.
    """
    # Tonight's dump is always present, or the freshness rule alone would
    # make every generated bucket unsafe and the rest would go untested.
    tonight = StoredObject(dump_key(NOW - timedelta(hours=2)), 100)
    objects = [o for o in objects if o.key != tonight.key] + [tonight]
    bucket = objects + foreign
    the_plan = retention.plan(bucket, NOW)
    if copies_made == "all":
        bucket = apply(bucket, the_plan)
    elif copies_made == "monthly-and-newest-week":
        # Every month kept and tonight's week kept, older weeks still to copy.
        newest = max(retention.dump_time(o.key.removeprefix("db/")) for o in objects)
        latest_week = f"weekly/{retention.week_period(newest)}/"
        made = [c for c in the_plan.copies if c.destination.startswith(("monthly/", latest_week))]
        bucket = apply(bucket, retention.Plan(copies=tuple(made), problems=()))
    if retention.switch_on_problems(bucket, NOW):
        return
    assert retention.plan(bucket, NOW).copies == ()
    assert retention.unrecognised_keys(bucket) == []
    for obj in bucket:
        if not obj.key.startswith("db/"):
            continue
        moment = retention.dump_time(obj.key.removeprefix("db/"))
        assert moment is not None
        if obj.size > 0:
            month = retention.month_period(moment)
            assert any(o.key.startswith(f"monthly/{month}/") and o.size > 0 for o in bucket)


# The job's four times of day (backups_window). The first is the one time the
# dump was made before #2236.
TIMES_A_DAY = [time(3, 30), time(9, 30), time(15, 30), time(21, 30)]


def expiry_ages() -> dict[str, timedelta]:
    """How long each prefix is kept, from the rules file the button sends to R2.

    acceptance.sh pins the Linode ages equal to these.
    """
    rules = json.loads((_INFRA / "r2/backup-lifecycle.json").read_text())["rules"]
    return {
        rule["conditions"]["prefix"]: timedelta(
            seconds=rule["deleteObjectsTransition"]["condition"]["maxAge"]
        )
        for rule in rules
        if "deleteObjectsTransition" in rule
    }


def run_the_jobs(times: list[time], first_day: datetime, days: int, *, expire: bool) -> set[str]:
    """The keys in a bucket late on the last of ``days`` days of dumps at ``times``.

    ``expire`` is the switch: it adds the rules for db/ and weekly/. The one for recent/
    is always on.
    """
    ages = {p: age for p, age in expiry_ages().items() if expire or p == "recent/"}
    uploaded: dict[str, datetime] = {}

    def still_kept(now: datetime) -> dict[str, datetime]:
        return {
            key: made
            for key, made in uploaded.items()
            if now - made < ages.get(key.partition("/")[0] + "/", timedelta.max)
        }

    for day in range(days):
        for at in times:
            now = datetime.combine(first_day + timedelta(days=day), at, tzinfo=UTC)
            uploaded = still_kept(now)
            bucket = [StoredObject(key, 1000) for key in uploaded]
            file_name = dump_key(now).removeprefix("db/")
            uploaded[retention.dump_prefix(bucket, file_name) + file_name] = now
            bucket = [StoredObject(key, 1000) for key in uploaded]
            for copy in retention.plan(bucket, now).copies:
                uploaded[copy.destination] = now
            after = [StoredObject(key, 1000) for key in uploaded]
            assert retention.freshness_problems(after, now) == []
            assert retention.overdue_recent_problems(after, now) == []
            assert retention.unrecognised_keys(after) == []
    last_day = first_day + timedelta(days=days - 1)
    return set(still_kept(datetime.combine(last_day, time(22, 0), tzinfo=UTC)))


def test_a_month_of_four_dumps_a_day_keeps_what_one_a_day_kept():
    """October 2026: 31 days, 124 dumps, five ISO weeks begun, one month."""
    first_day = datetime(2026, 10, 1, tzinfo=UTC)
    for expire in (False, True):
        once = run_the_jobs(TIMES_A_DAY[:1], first_day, 31, expire=expire)
        four = run_the_jobs(TIMES_A_DAY, first_day, 31, expire=expire)
        recent = {key for key in four if key.startswith("recent/")}

        # Every daily, weekly and monthly copy is the same dump under the same key.
        assert four - recent == once
        assert len([k for k in once if k.startswith("weekly/")]) == 5
        assert len([k for k in once if k.startswith("monthly/")]) == 1
        assert len([k for k in once if k.startswith("db/")]) == (14 if expire else 31)
        # Whatever the switches say, three extra dumps on each of three days are all
        # that is added.
        assert len(recent) == 9


@settings(max_examples=300, deadline=None)
@given(dumps)
def test_each_day_keeps_its_first_good_dump_as_the_daily_copy(objects):
    """However many dumps a day has, and whichever were missed or empty."""
    placed: list[StoredObject] = []
    for obj in sorted(objects, key=lambda o: o.key):
        file_name = obj.key.removeprefix("db/")
        prefix = retention.dump_prefix(placed, file_name)
        placed.append(StoredObject(prefix + file_name, obj.size))
        # The offsite job can be run again for a dump it has already copied.
        assert retention.dump_prefix(placed, file_name) == prefix

    firsts: dict[object, str] = {}
    for obj in sorted(objects, key=lambda o: o.key):
        if obj.size > 0:
            firsts.setdefault(retention.dump_time(obj.key.removeprefix("db/")).date(), obj.key)
    assert {o.key for o in placed if o.key.startswith("db/") and o.size > 0} == set(firsts.values())


def test_a_fresh_dump_under_recent_counts_as_the_newest():
    """At 21:35 the day's kept dump is 18 hours old and the newest is five minutes old."""
    now = datetime(2026, 10, 7, 21, 35, tzinfo=UTC)
    morning = StoredObject(dump_key(datetime(2026, 10, 7, 3, 30, tzinfo=UTC)), 1000)
    evening = StoredObject("recent/arxii-20261007T213000Z.sql.gz", 1000)
    objects = apply([morning], retention.plan([morning], now))

    assert any("older than" in p for p in retention.freshness_problems(objects, now))
    assert retention.freshness_problems([*objects, evening], now) == []


def test_recent_dumps_that_outlived_their_rule_fail_the_run():
    """The rule for recent/ was never set, or does not work: the dumps add up."""
    kept_for = expiry_ages()["recent/"]
    limit = timedelta(days=retention.RECENT_OVERDUE_DAYS)
    # A store may round an expiry up to midnight and take a day to delete.
    assert kept_for + timedelta(days=2) < limit <= kept_for * 3

    def extra(age: timedelta) -> StoredObject:
        return StoredObject(dump_key(NOW - age).replace("db/", "recent/"), 1000)

    working = [extra(timedelta(hours=6)), extra(kept_for + timedelta(days=2))]
    assert retention.overdue_recent_problems(working, NOW) == []

    left = [extra(limit + timedelta(hours=1)), extra(limit + timedelta(days=20))]
    (problem,) = retention.overdue_recent_problems([*working, *left], NOW)
    assert "recent/ holds 2 dump(s) older than 7 days" in problem
    assert left[1].key in problem
    assert problem in retention.switch_on_problems([*working, *left], NOW)
    # The same age under a prefix the switches govern is no such problem.
    old_daily = StoredObject(dump_key(NOW - timedelta(days=60)), 1000)
    assert retention.overdue_recent_problems([old_daily], NOW) == []


class ListedStore:
    """Stands in for the aws CLI: lists ``keys``, and records every S3 operation."""

    def __init__(self, keys: list[str]) -> None:
        self.keys = keys
        self.operations: list[str] = []

    def run(self, argv, **_kwargs):
        args = list(argv)
        operation = args[args.index("s3api") + 1]
        self.operations.append(operation)
        if operation == "list-objects-v2":
            prefix = args[args.index("--prefix") + 1]
            found = [{"Key": k, "Size": 1000} for k in self.keys if k.startswith(prefix)]
            out = json.dumps({"Contents": found})
        else:  # the lifecycle rules, which the on-box key may not read
            return retention.subprocess.CompletedProcess([], 254, b"", b"AccessDenied")
        return retention.subprocess.CompletedProcess([], 0, out.encode(), b"")


def test_the_offsite_run_says_when_the_recent_rule_does_not_work(monkeypatch, capsys):
    """Exit 1 keeps the retention stamp stale, which is what the heartbeat alerts on."""
    # On the real clock this failed in the first hour of every month (#6191).
    now = NOW
    monkeypatch.setattr(retention, "datetime", Mock(wraps=datetime, now=lambda _tz: now))
    monkeypatch.setenv("R2_KEY", "stand-in")
    monkeypatch.setattr(retention.shutil, "which", lambda _name: "/usr/local/bin/aws")
    today = StoredObject(dump_key(now - timedelta(hours=1)), 1000)
    fine = [o.key for o in apply([today], retention.plan([today], now))]
    left = dump_key(now - timedelta(days=10)).replace("db/", "recent/")
    argv = ["sync", "--endpoint", "https://r2.example", "--bucket", "offsite"]
    argv += ["--access-key-env", "R2_KEY", "--secret-key-env", "R2_KEY"]

    for keys, code in ((fine, 0), ([*fine, left], 1)):
        store = ListedStore(keys)
        monkeypatch.setattr(retention.subprocess, "run", store.run)

        assert retention.main(argv) == code
        out = capsys.readouterr().out
        assert ("PROBLEM: recent/ holds 1 dump(s) older than 7 days" in out) == bool(code)
        assert (retention.VERDICT_NOT_SAFE in out) == bool(code)
        # It reports, and leaves the deleting to the bucket's rule.
        assert set(store.operations) == {"list-objects-v2", "get-bucket-lifecycle-configuration"}


def test_a_rule_that_deletes_outside_db_and_weekly_is_a_problem():
    rules = [
        {"ID": "expire-recent-dumps", "Prefix": "recent/", "Expiration": {"Days": 3}},
        {"ID": "expire-daily-dumps", "Prefix": "db/", "Expiration": {"Days": 14}},
        {"ID": "w", "Filter": {"Prefix": "weekly/"}, "Expiration": {"Days": 56}},
        {"ID": "abort", "Filter": {"Prefix": ""}, "AbortIncompleteMultipartUpload": {}},
        {"ID": "bad-all", "Filter": {}, "Expiration": {"Days": 1}},
        {"ID": "bad-monthly", "Filter": {"And": {"Prefix": "monthly/"}}, "Transitions": []},
    ]
    problems = retention.lifecycle_problems(rules)
    assert len(problems) == 2
    assert "'bad-all'" in problems[0]
    assert "'bad-monthly'" in problems[1]


def test_the_monthly_copy_read_back_is_one_whose_source_is_long_gone():
    old = StoredObject("monthly/2026-10/arxii-20261001T033000Z.sql.gz", 50)
    older = StoredObject("monthly/2026-09/arxii-20260901T033000Z.sql.gz", 50)
    recent = StoredObject("monthly/2027-01/arxii-20270101T033000Z.sql.gz", 50)
    assert retention.monthly_copy_to_test([older, old, recent], NOW) == old
    assert retention.monthly_copy_to_test([recent], NOW) == recent
    note = StoredObject("monthly/2027-01/placeholder.txt", 5)
    assert retention.monthly_copy_to_test([recent, note], NOW) == recent
    assert retention.monthly_copy_to_test([note], NOW) is None


# What Cloudflare R2 answered every night from 2026-12-10 to 2026-12-18 (issue #5572).
R2_REFUSAL = (
    b"An error occurred (NotImplemented) when calling the CopyObject operation: "
    b"Header 'x-amz-tagging-directive' with value 'REPLACE' not implemented"
)

# `aws s3api copy-object` options whose headers R2's CopyObject does not implement,
# from Cloudflare's "S3 API compatibility" table as it read on 2026-12-18
# (https://developers.cloudflare.com/r2/api/s3/api/). `--metadata-directive` is
# implemented and is not listed here.
R2_UNIMPLEMENTED_COPY_OPTIONS = (
    "--tagging",
    "--tagging-directive",
    "--acl",
    "--grant-full-control",
    "--grant-read",
    "--grant-read-acp",
    "--grant-write-acp",
    "--server-side-encryption",
    "--ssekms-key-id",
    "--ssekms-encryption-context",
    "--bucket-key-enabled",
    "--object-lock-mode",
    "--object-lock-retain-until-date",
    "--object-lock-legal-hold-status",
    "--website-redirect-location",
    "--request-payer",
    "--expected-bucket-owner",
    "--expected-source-bucket-owner",
    "--checksum-algorithm",
)


class R2Store:
    """Stands in for version 2 of the aws CLI pointed at an R2 bucket.

    Its refusals are R2's, each observed or documented:

    * ``aws s3 cp --copy-props none`` between two keys sends
      ``x-amz-tagging-directive: REPLACE``. R2 refused it every night (observed).
    * Any other ``aws s3 cp`` between two keys reads the source's tags for a copy
      over 8 MB, the size at which the CLI copies in parts. R2 has no
      ``GetObjectTagging`` (documented), and a nightly dump passed 8 MB in
      November 2026. The double refuses every such copy, whatever its size, because
      the script must not rely on a dump staying small.
    * ``aws s3api copy-object`` with an option from
      ``R2_UNIMPLEMENTED_COPY_OPTIONS`` is refused (documented).

    Every other command succeeds. It records the copies it accepted.
    """

    def __init__(self) -> None:
        self.copied: list[tuple[str, str]] = []
        self.commands: list[list[str]] = []

    def run(self, argv, **_kwargs):
        args = list(argv)
        self.commands.append(args)
        if "cp" in args and all(arg.startswith("s3://") for arg in args[-2:]):
            if "--copy-props" in args and args[args.index("--copy-props") + 1] == "none":
                return self._done(code=1, stderr=b"copy failed: " + R2_REFUSAL)
            return self._done(
                code=1,
                stderr=b"copy failed: An error occurred (NotImplemented) when calling "
                b"the GetObjectTagging operation: GetObjectTagging not implemented",
            )
        if "copy-object" in args:
            refused = [option for option in R2_UNIMPLEMENTED_COPY_OPTIONS if option in args]
            if refused:
                return self._done(code=254, stderr=R2_REFUSAL)
            source = args[args.index("--copy-source") + 1]
            bucket = args[args.index("--bucket") + 1]
            key = args[args.index("--key") + 1]
            self.copied.append((source, f"{bucket}/{key}"))
            return self._done()
        return self._done()

    @staticmethod
    def _done(code: int = 0, stdout: bytes = b"", stderr: bytes = b""):
        return retention.subprocess.CompletedProcess([], code, stdout, stderr)


def test_a_copy_inside_an_r2_bucket_is_made(monkeypatch):
    """Regression for #5572. R2 refuses a copy that carries a tagging directive, so the
    nightly offsite job made no weekly or monthly copy from the day retention shipped."""
    store = R2Store()
    monkeypatch.setattr(retention.subprocess, "run", store.run)
    monkeypatch.setattr(retention.shutil, "which", lambda _name: "/usr/local/bin/aws")
    bucket = retention.Bucket("https://r2.example", "arxii-offsite-arx2", "auto", {})

    # December 2026's first dump: 13 MB, over the size at which `s3 cp` copies in parts.
    bucket.copy(
        retention.Copy(
            "db/arxii-20261201T033020Z.sql.gz",
            "monthly/2026-12/arxii-20261201T033020Z.sql.gz",
            13215961,
        )
    )

    assert store.copied == [
        (
            "arxii-offsite-arx2/db/arxii-20261201T033020Z.sql.gz",
            "arxii-offsite-arx2/monthly/2026-12/arxii-20261201T033020Z.sql.gz",
        )
    ]
    (command,) = store.commands
    assert command[:3] == ["aws", "--endpoint-url", "https://r2.example"]
    assert command[command.index("--region") + 1] == "auto"
