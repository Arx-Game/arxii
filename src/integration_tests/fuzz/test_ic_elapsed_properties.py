"""Fuzz: the in-game time that passed between two real moments, as a property (#5674).

The rule, from the issue: "adds up only the stretches when the clock was running, each at
its own speed", and "Setting the date gives the same population and sun exposure as today",
where today "the years skipped add nothing". It holds for any changes staff make to the clock
in any order, and for any two moments, whichever changes fall between them.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.db import connection
from django.test.utils import CaptureQueriesContext
from evennia.accounts.models import AccountDB
from hypothesis import given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory
from world.game_clock.constants import AgeHandling
from world.game_clock.factories import GameClockFactory
from world.game_clock.models import GameClock, GameClockHistory
from world.game_clock.services import (
    get_ic_elapsed,
    pause_clock,
    set_clock,
    set_time_ratio,
    unpause_clock,
)

OPENED = datetime(2026, 1, 1, tzinfo=UTC)

#: What staff do, each after some real hours: start or stop the clock, change its speed,
#: or set its date to a year before or after the one it shows.
changes = st.lists(
    st.tuples(
        st.integers(1, 500),
        st.one_of(
            st.just(("start or stop", 0)),
            st.tuples(st.just("speed"), st.sampled_from([0.5, 1.0, 3.0, 12.0])),
            st.tuples(st.just("date"), st.integers(200, 3000)),
        ),
    ),
    max_size=12,
)


def _forget_the_clock() -> None:
    """Drop the cached clock rows, as a server restart does. One generated example must not
    read the rows of the one before it, which its rollback took out of the database."""
    for model in (GameClock, GameClockHistory):
        model.flush_instance_cache(force=True)
        model.objects.flush_all_cache()
        model.objects.flush_singleton_cache()


class InGameTimeBetweenTwoMoments(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff_pk = AccountFactory(is_staff=True).pk

    @given(
        created_paused=st.booleans(),
        changes=changes,
        first=st.integers(-200, 7000),
        second=st.integers(-200, 7000),
    )
    def test_only_the_time_the_clock_ran_counts_and_at_the_speed_it_ran(
        self,
        created_paused: bool,
        changes: list[tuple[int, tuple[str, float]]],
        first: int,
        second: int,
    ) -> None:
        _forget_the_clock()
        staff = AccountDB.objects.get(pk=self.staff_pk)
        GameClockFactory(
            anchor_real_time=OPENED,
            anchor_ic_time=datetime(1000, 1, 1, tzinfo=UTC),
            time_ratio=3.0,
            paused=created_paused,
        )
        # The oracle: the hour each stretch began and its in-game hours to a real one.
        hour, running, speed = 0, not created_paused, 3.0
        stretches = [(float("-inf"), speed if running else 0.0)]
        for wait, (kind, value) in changes:
            hour += wait
            with patch("django.utils.timezone.now", return_value=OPENED + timedelta(hours=hour)):
                if kind == "speed":
                    set_time_ratio(ratio=value, changed_by=staff)
                    speed = value
                elif kind == "date":
                    set_clock(
                        new_ic_time=datetime(int(value), 1, 1, tzinfo=UTC),
                        changed_by=staff,
                        age_handling=AgeHandling.KEPT,
                    )
                elif running:
                    pause_clock(changed_by=staff)
                    running = False
                else:
                    unpause_clock(changed_by=staff)
                    running = True
            stretches.append((hour, speed if running else 0.0))

        ends = [began for began, _ in stretches[1:]] + [float("inf")]
        expected_hours = sum(
            max(0.0, min(second, ended) - max(first, began)) * hours_per_hour
            for (began, hours_per_hour), ended in zip(stretches, ends, strict=True)
        )

        def elapsed() -> timedelta | None:
            return get_ic_elapsed(OPENED + timedelta(hours=first), OPENED + timedelta(hours=second))

        _forget_the_clock()
        counted = elapsed()
        assert counted is not None
        assert abs(counted - timedelta(hours=expected_hours)) < timedelta(milliseconds=1)

        with CaptureQueriesContext(connection) as repeat:
            assert elapsed() == counted
        assert len(repeat) == 0, "a repeat read runs no query"
