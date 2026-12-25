"""A visitor with no account reads the planned-downtime banner (#3194, #5697).

Which downtime is announced is in ``fuzz/test_next_downtime_properties.py``."""

from __future__ import annotations

from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from integration_tests.harness import JourneyCase
from world.downtime.factories import DowntimeWindowFactory

NEXT = "/api/downtime/next/"


@override_settings(SCHEDULED_SHUTDOWN_FILE="/nonexistent/scheduled")
class ReadingTheDowntimeBanner(JourneyCase):
    def test_a_visitor_reads_the_next_downtime_and_its_message(self) -> None:
        quiet = self.api().get(NEXT)
        self.assertEqual(quiet.status_code, 200, quiet.content)
        self.assertEqual(quiet.json(), {"downtime": None})

        starts = (timezone.now() + timedelta(hours=3)).replace(microsecond=0)
        DowntimeWindowFactory(
            starts_at=starts, expected_duration_minutes=45, message="Database maintenance"
        )

        banner = self.api().get(NEXT).json()["downtime"]

        self.assertEqual(banner["message"], "Database maintenance")
        self.assertEqual(banner["expected_duration_minutes"], 45)
        self.assertEqual(banner["source"], "staff")
        self.assertEqual(banner["starts_at"], starts.strftime("%Y-%m-%dT%H:%M:%SZ"))
