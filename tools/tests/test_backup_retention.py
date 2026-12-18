"""The backup copy planner keeps one dump per month and per recent week (#3152).

The rules come from the spec on #3152: the earliest dump of every month is kept
under ``monthly/`` and the earliest dump of every ISO week in the last 56 days
under ``weekly/``; the planner only ever adds objects, never writes to a key
that exists, and counts a period as kept only when its folder holds a complete
dump from that period.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import importlib.util
from pathlib import Path
import sys

from hypothesis import given, settings, strategies as st

_SOURCE = (
    Path(__file__).resolve().parents[2]
    / "infra/ansible/roles/backups/files/arxii_backup_retention.py"
)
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


def test_a_rule_that_deletes_outside_db_and_weekly_is_a_problem():
    rules = [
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
