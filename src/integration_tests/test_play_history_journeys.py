"""Journey for the History panel's conversations outside a scene (#5482).

Two rooms, no scene running in either. People pose by typing the line through the command
handler, and the History panel's list is read back over REST as each of them would.
"""

from __future__ import annotations

from typing import Any

from django.test import tag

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
