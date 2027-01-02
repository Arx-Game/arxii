"""Anyone may read what a released version changed (#6241)."""

from unittest.mock import patch

from django.core.cache import cache
import requests

from integration_tests.harness import JourneyCase

URL = "/api/patch-notes/"
GENERATED = (
    "## What's Changed\r\n* Bug fix: a backup test by @someone in https://github.com/x/y/pull/1"
)


def _release(version: str, day: int, body: str | None, **changes: object) -> dict:
    return {
        "tag_name": version,
        "published_at": f"2027-01-{day:02}T12:00:00Z",
        "body": body,
        "draft": False,
        "prerelease": False,
    } | changes


class GitHub:
    """Stands in for api.github.com at the HTTP call, and keeps what it was asked."""

    def __init__(self) -> None:
        self.releases: list[dict] = []
        self.down = False
        self.asked: list[tuple[str, dict]] = []

    def get(self, url: str, *, headers: dict, timeout: int) -> requests.Response:  # noqa: ARG002
        self.asked.append((url, headers))
        if self.down:
            raise requests.ConnectionError
        response = requests.Response()
        response.status_code = 200
        response.json = lambda: self.releases
        return response


class ReadingThePatchNotes(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        cache.delete("patch_notes")
        self.addCleanup(cache.delete, "patch_notes")
        self.github = GitHub()
        self.enterContext(patch("core_management.github_rest.requests.get", self.github.get))
        self.clock = 1_000_000.0
        self.enterContext(patch("web.patch_notes.time.time", lambda: self.clock))

    def read(self):
        return self.api().get(URL)

    def test_a_visitor_reads_only_what_was_written_for_players(self):
        self.github.releases = [
            _release("v0.2.0", 5, f"Ravens now fly.\r\n\r\n{GENERATED}"),
            _release("v0.3.0", 9, "### Duels\n\nA duel ends.\n\n**Full Changelog**: https://x"),
            _release("v0.2.1", 6, GENERATED),
            _release("v0.1.0", 1, None),
            _release("v0.4.0", 10, "Not live yet.", prerelease=True),
            _release("v0.5.0", 11, "Still being written.", draft=True),
        ]

        response = self.read()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [(note["version"], note["text"]) for note in response.json()],
            [("v0.3.0", "### Duels\n\nA duel ends."), ("v0.2.0", "Ravens now fly.")],
        )
        self.assertNotIn("Authorization", self.github.asked[0][1])

    def test_an_edit_on_github_shows_within_minutes_and_an_outage_keeps_the_last_notes(self):
        self.github.releases = [_release("v0.2.0", 5, "Ravens fly.")]
        self.read()
        self.github.releases = [_release("v0.2.0", 5, "Ravens fly at night.")]

        self.assertEqual(self.read().json()[0]["text"], "Ravens fly.")
        self.assertEqual(len(self.github.asked), 1)
        self.clock += 301
        self.assertEqual(self.read().json()[0]["text"], "Ravens fly at night.")

        self.github.down = True
        self.clock += 301
        self.assertEqual(self.read().json()[0]["text"], "Ravens fly at night.")

    def test_notes_that_were_never_read_are_not_reported_as_empty(self):
        self.github.down = True
        self.assertEqual(self.read().status_code, 503)

        self.github.down = False
        self.clock += 301
        self.assertEqual(self.read().json(), [])
