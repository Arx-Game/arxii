"""Fuzz: which downtime the banner announces (#5697).

The rules, from ``world/downtime/services.py`` and the model's help text (#3194): the banner
shows the soonest downtime that is still to come or still running, from two sources. Staff
declare windows, and a window that was called off is never announced. The host's own reboot is
read from systemd's scheduled-shutdown file, and a file that is missing, stale or cannot be
read is no reboot, never an error.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
import tempfile

from django.test import override_settings
from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.downtime.constants import DowntimeSource
from world.downtime.factories import DowntimeWindowFactory
from world.downtime.services import get_next_downtime

# What players are told of the host's own restart: it takes about five minutes.
REBOOT_MINUTES = 5
REBOOT_MESSAGE = "Automatic security update: the server will restart briefly."

# Whole minutes from now, never 0, so no case sits on the moment the test runs in. Staff
# windows start at an odd minute and reboots at an even one, so no two sources ever tie.
window_starts = st.integers(-700, 700).map(lambda n: 2 * n + 1)
reboots = st.integers(-700, 700).filter(bool).map(lambda n: 2 * n)
windows = st.lists(
    st.tuples(window_starts, st.integers(1, 600).map(lambda n: 2 * n), st.booleans()),
    max_size=4,
    unique_by=lambda window: window[0],
)
broken_files = st.one_of(
    st.text(alphabet=st.characters(codec="ascii"), max_size=40).filter(
        lambda text: "USEC" not in text
    ),
    st.sampled_from(["USEC=\n", "USEC=soon\nMODE=reboot\n", "USEC\n", "USEC=-5\n"]),
)


def _systemd_file(moment: datetime) -> str:
    return f"USEC={int(moment.timestamp()) * 1_000_000}\nWARN_WALL=1\nMODE=reboot\n"


class NextDowntimeProperties(HypothesisTestCase):
    def _next(self, content: str | None):
        """The announced downtime with ``content`` as systemd's file (None: no such file)."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "scheduled"
            if content is not None:
                path.write_text(content)
            with override_settings(SCHEDULED_SHUTDOWN_FILE=str(path)):
                return get_next_downtime()

    @given(planned=windows, reboot=st.one_of(st.none(), reboots))
    @example(planned=[], reboot=None)
    @example(planned=[(361, 30, False)], reboot=None)  # still to come
    @example(planned=[(361, 30, True)], reboot=None)  # called off
    @example(planned=[(-181, 30, False)], reboot=None)  # over
    @example(planned=[(-11, 60, False)], reboot=None)  # still running
    @example(planned=[(721, 30, False), (121, 30, False)], reboot=None)  # the sooner of two
    @example(planned=[(-301, 16, False), (361, 30, False)], reboot=None)  # over, then the next
    @example(planned=[(1201, 30, False)], reboot=240)  # the reboot comes first
    @example(planned=[(121, 30, True)], reboot=600)  # the sooner one was called off
    @settings(max_examples=30, deadline=None)
    def test_the_soonest_downtime_that_is_not_over_is_announced(
        self, planned: list[tuple[int, int, bool]], reboot: int | None
    ) -> None:
        flush_cache()
        now = timezone.now()
        due = []
        for start, minutes, called_off in planned:
            window = DowntimeWindowFactory(
                starts_at=now + timedelta(minutes=start),
                expected_duration_minutes=minutes,
                canceled_at=now if called_off else None,
            )
            if start + minutes > 0 and not called_off:
                due.append((window.starts_at, DowntimeSource.STAFF, minutes, window.message))
        content = None
        if reboot is not None:
            moment = (datetime.now(tz=UTC) + timedelta(minutes=reboot)).replace(microsecond=0)
            content = _systemd_file(moment)
            if reboot + REBOOT_MINUTES > 0:
                due.append((moment, DowntimeSource.SYSTEM, REBOOT_MINUTES, REBOOT_MESSAGE))

        found = self._next(content)

        if not due:
            self.assertIsNone(found)
            return
        self.assertIsNotNone(found)
        self.assertEqual(
            (found.starts_at, found.source, found.expected_duration_minutes, found.message),
            sorted(due)[0],
        )

    def test_the_hosts_own_reboot_is_announced_until_it_has_happened(self) -> None:
        now = datetime.now(tz=UTC).replace(microsecond=0)
        reboot = now + timedelta(hours=4)

        found = self._next(_systemd_file(reboot))
        self.assertEqual((found.starts_at, found.source), (reboot, DowntimeSource.SYSTEM))
        self.assertEqual(found.message, REBOOT_MESSAGE)
        self.assertEqual(found.expected_duration_minutes, REBOOT_MINUTES)

        # The file outlives the reboot it was written for, and is not there when none is planned.
        self.assertIsNone(self._next(_systemd_file(now - timedelta(hours=2))))
        self.assertIsNone(self._next(None))

        # Beside a staff window, whichever comes first is the one announced.
        DowntimeWindowFactory(starts_at=now + timedelta(hours=20))
        self.assertEqual(self._next(_systemd_file(reboot)).source, DowntimeSource.SYSTEM)
        later = _systemd_file(now + timedelta(hours=30))
        self.assertEqual(self._next(later).source, DowntimeSource.STAFF)

    @given(content=broken_files)
    @example(content="not a systemd file at all")
    @settings(max_examples=30, deadline=None)
    def test_a_file_that_names_no_time_is_no_reboot(self, content: str) -> None:
        self.assertIsNone(self._next(content))
