"""Journey for the History panel's conversations outside a scene (#5482).

Two rooms, no scene running in either. People pose by typing the line through the command
handler, and the History panel's list is read back over REST as each of them would.
"""

from __future__ import annotations

from datetime import timedelta
import re
from typing import Any

from django.db import connection
from django.test import tag
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from integration_tests.harness import JourneyCase


class QuietRoomsAreSeparateConversations(JourneyCase):
    """Ysmay poses in the Lantern and Hobb in the Street."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.street = self.make_room("The Street")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.street)

    def conversations(self, character) -> list[dict[str, Any]]:
        """The History panel's default list: the reader's own relevant conversations."""
        client = self.api(self.account_of(character))
        response = client.get("/api/play/conversations/", {"relevant": "true"})
        self.assertEqual(response.status_code, 200, response.content)
        return response.data["results"]

    @tag("regression")
    def test_each_room_is_its_own_titled_conversation(self) -> None:
        """Regression for #5482. Every scene-less line pooled under "General conversation"."""
        self.telnet(self.ysmay, "pose raises a glass to the rafters.")
        self.telnet(self.hobb, "pose sweeps the cobbles clear.")

        ysmay_rows = self.conversations(self.ysmay)
        hobb_rows = self.conversations(self.hobb)

        self.assertEqual([row["title"] for row in ysmay_rows], ["The Lantern (no scene)"])
        self.assertEqual([row["title"] for row in hobb_rows], ["The Street (no scene)"])
        self.assertEqual(ysmay_rows[0]["participants"], ["Ysmay"])
        self.assertIn("raises a glass", ysmay_rows[0]["excerpt"])
        self.assertNotIn("cobbles", str(ysmay_rows))


class AWholeEveningIsQuickToRead(JourneyCase):
    """Ysmay's page reads her conversations on every load and on every step she takes.

    The lines are kept in one table for each month, and the months of later years are there
    already. The database spent far longer planning her list than reading it.
    """

    MONTH_TABLE = re.compile(r"\barxii_interaction_(\d{6})\b")

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.street = self.make_room("The Street")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.bram = self.make_player("Bram", room=self.street)

    def read(self, character, path: str) -> tuple[Any, list[str]]:
        """The answer of ``path``, and the statements that asked which lines she may read."""
        client = self.api(self.account_of(character))
        with CaptureQueriesContext(connection) as queries:
            response = client.get(path)
        self.assertEqual(response.status_code, 200, response.content)
        gates = [q["sql"] for q in queries if " UNION " in q["sql"]]
        self.assertTrue(gates, "no statement asked which lines she may read")
        return response.data, gates

    def months_read(self, statement: str) -> set[str]:
        with connection.cursor() as cursor:
            cursor.execute("EXPLAIN " + statement.replace("%", "%%"), [])
            plan = "\n".join(row[0] for row in cursor.fetchall())
        return set(self.MONTH_TABLE.findall(plan))

    @tag("regression")
    def test_no_read_of_the_lines_looks_into_the_months_ahead(self) -> None:
        """Regression for the play navigator of a full hall, slow with 125 lines in the game."""
        self.telnet(self.ysmay, "scene start The Lantern Hour")
        self.telnet(self.hobb, "pose raises a glass to the rafters.")
        scene_id = self.ysmay.location.active_scene.pk
        last = f"{timezone.now() + timedelta(days=1):%Y%m}"

        for path in (
            "/api/play/conversations/?relevant=1",
            f"/api/interactions/?scene={scene_id}",
            f"/api/scenes/{scene_id}/highlight-reel/",
        ):
            with self.subTest(path=path):
                _answer, gates = self.read(self.ysmay, path)
                months = set().union(*(self.months_read(gate) for gate in gates))
                self.assertIn(f"{timezone.now():%Y%m}", months)
                self.assertEqual({month for month in months if month > last}, set())

    @tag("regression")
    def test_her_own_list_holds_each_line_once_without_sorting_out_copies(self) -> None:
        """Regression for the play navigator of a full hall, slow with 125 lines in the game.

        What she wrote, was told or was named in, and a scene she was in, are hers. A line of
        a room she never stood in is not.
        """
        self.telnet(self.hobb, "whisper Ysmay=The cellar, at midnight.")
        self.telnet(self.hobb, "pose @Ysmay nods across the taproom.")
        self.telnet(self.bram, "pose sweeps the cobbles clear.")

        answer, gates = self.read(self.ysmay, "/api/play/conversations/?relevant=1")

        self.assertEqual(
            {row["title"] for row in answer["results"]},
            {"Whisper with Hobb", "The Lantern (no scene)"},
        )
        self.assertFalse([gate for gate in gates if gate.startswith("SELECT DISTINCT")])
