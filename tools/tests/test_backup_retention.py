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
