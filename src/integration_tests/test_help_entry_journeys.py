"""Help entries: staff write one, a player reads it on the web and over telnet (#5346).

The web reads Evennia's own help table through ``/api/help/entries/``. Telnet reads the
same rows through Evennia's ``help`` command. These journeys go through both seams.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from evennia.help.models import HelpEntry
from evennia.utils.create import create_help_entry
from rest_framework import status

from integration_tests.harness import JourneyCase
from world.help.constants import HelpTextField
from world.help.models import HelpHoverText, HelpTextVersion

ENTRIES = "/api/help/entries/"
MAIN_TEXT = "Where your character was raised, and by whom."
HOVER_TEXT = "The household you grew up in."


class HelpEntryCase(JourneyCase):
    """A player in a room, and a staff account, both able to reach the API."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room()
        self.brenna = self.make_player("Brenna", room=self.room)
        self.player = self.account_of(self.brenna)
        self.staff = get_user_model().objects.create_user(
            username="warden", password="pw", is_staff=True, is_superuser=True
        )

    def write_beginnings(self) -> int:
        """Staff save the Beginnings entry through the API; returns its id."""
        response = self.api(self.staff).post(
            ENTRIES,
            {
                "name": "Beginnings",
                "text": MAIN_TEXT,
                "hover_text": HOVER_TEXT,
                "aliases": ["Beginning"],
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        return response.data["id"]


class ReadingAnEntryTests(HelpEntryCase):
    def test_a_player_reads_the_entry_staff_wrote_on_the_web(self) -> None:
        entry_id = self.write_beginnings()

        listing = self.api(self.player).get(ENTRIES)
        self.assertEqual(listing.status_code, status.HTTP_200_OK)
        rows = {row["name"]: row for row in listing.data["results"]}
        self.assertEqual(rows["Beginnings"]["hover_text"], HOVER_TEXT)
        self.assertEqual(rows["Beginnings"]["aliases"], ["beginning"])
        self.assertNotIn("text", rows["Beginnings"])

        detail = self.api(self.player).get(f"{ENTRIES}{entry_id}/")
        self.assertEqual(detail.data["text"], MAIN_TEXT)
        self.assertEqual(detail.data["hover_text"], HOVER_TEXT)

    def test_a_name_or_an_alias_finds_the_entry_in_any_letter_case(self) -> None:
        self.write_beginnings()
        for asked in ("BEGINNINGS", "  beginnings ", "Beginning"):
            with self.subTest(asked=asked):
                found = self.api(self.player).get(ENTRIES, {"name": asked})
                self.assertEqual([row["name"] for row in found.data["results"]], ["Beginnings"])
        nothing = self.api(self.player).get(ENTRIES, {"name": "Heritage"})
        self.assertEqual(nothing.data["results"], [])

    def give_a_telnet_screen(self) -> None:
        """Evennia's ``help`` pages its text to a session; a journey character has none."""
        session = MagicMock(protocol_key="telnet")
        session.protocol_flags = {"SCREENWIDTH": {0: 78}, "SCREENHEIGHT": {0: 100}}
        screen = patch.object(self.brenna.sessions, "get", return_value=[session])
        screen.start()
        self.addCleanup(screen.stop)

    def test_telnet_help_prints_the_main_text_and_not_the_mouse_over_text(self) -> None:
        self.write_beginnings()
        self.give_a_telnet_screen()
        by_name = self.telnet(self.brenna, "help beginnings")
        self.assertIn(MAIN_TEXT, by_name)
        self.assertNotIn(HOVER_TEXT, by_name)
        by_alias = self.telnet(self.brenna, "help beginning")
        self.assertIn(MAIN_TEXT, by_alias)

    def test_a_staff_only_entry_is_absent_for_a_player_and_present_for_staff(self) -> None:
        locked = create_help_entry("Wardens", "Staff notes.", locks="read:perm(Admin)")
        seen_by_player = self.api(self.player).get(ENTRIES)
        self.assertNotIn("Wardens", [row["name"] for row in seen_by_player.data["results"]])
        refused = self.api(self.player).get(f"{ENTRIES}{locked.pk}/")
        self.assertEqual(refused.status_code, status.HTTP_404_NOT_FOUND)
        seen_by_staff = self.api(self.staff).get(ENTRIES)
        self.assertIn("Wardens", [row["name"] for row in seen_by_staff.data["results"]])

    def test_a_signed_out_visitor_reads_nothing(self) -> None:
        self.write_beginnings()
        response = self.api().get(ENTRIES)
        self.assertIn(
            response.status_code, {status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN}
        )


class SavingAnEntryTests(HelpEntryCase):
    def test_a_save_credits_the_staff_account_and_keeps_the_text_it_replaced(self) -> None:
        entry_id = self.write_beginnings()
        hover = HelpHoverText.objects.get(entry_id=entry_id)
        self.assertEqual(hover.written_by.name, "warden")

        changed = self.api(self.staff).put(
            f"{ENTRIES}{entry_id}/",
            {"name": "Beginnings", "text": "A new text.", "hover_text": HOVER_TEXT, "aliases": []},
            format="json",
        )
        self.assertEqual(changed.status_code, status.HTTP_200_OK, changed.data)
        self.assertEqual(changed.data["text"], "A new text.")
        self.assertEqual(changed.data["aliases"], [])

        kept = HelpTextVersion.objects.get(entry_id=entry_id)
        self.assertEqual((kept.field, kept.text), (HelpTextField.TEXT, MAIN_TEXT))
        self.assertEqual(kept.saved_by, self.staff)

    def test_restoring_an_earlier_version_keeps_the_text_it_replaces(self) -> None:
        entry_id = self.write_beginnings()
        self.api(self.staff).put(
            f"{ENTRIES}{entry_id}/",
            {"name": "Beginnings", "text": "A new text.", "hover_text": HOVER_TEXT},
            format="json",
        )
        versions = self.api(self.staff).get(f"{ENTRIES}{entry_id}/versions/")
        self.assertEqual([row["text"] for row in versions.data], [MAIN_TEXT])

        restored = self.api(self.staff).post(
            f"{ENTRIES}{entry_id}/restore/", {"version": versions.data[0]["id"]}, format="json"
        )
        self.assertEqual(restored.data["text"], MAIN_TEXT)
        after = self.api(self.staff).get(f"{ENTRIES}{entry_id}/versions/")
        self.assertEqual({row["text"] for row in after.data}, {MAIN_TEXT, "A new text."})

    def test_a_save_changes_words_only_and_never_the_lock_or_the_category(self) -> None:
        locked = create_help_entry(
            "Wardens", "Staff notes.", category="Staff", locks="read:perm(Admin)"
        )
        response = self.api(self.staff).put(
            f"{ENTRIES}{locked.pk}/",
            {
                "name": "Wardens",
                "text": "New staff notes.",
                "hover_text": "",
                "category": "General",
                "locks": "read:all()",
                "db_lock_storage": "read:all()",
                "db_help_category": "General",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        stored = HelpEntry.objects.get(pk=locked.pk)
        self.assertEqual(stored.db_entrytext, "New staff notes.")
        self.assertEqual(stored.db_help_category, "Staff")
        self.assertEqual(stored.db_lock_storage, "read:perm(Admin)")

    def test_a_name_another_entry_answers_to_is_refused_and_nothing_changes(self) -> None:
        entry_id = self.write_beginnings()
        for taken in ("beginnings", "Beginning"):
            with self.subTest(taken=taken):
                response = self.api(self.staff).post(
                    ENTRIES, {"name": taken, "text": "Other."}, format="json"
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(HelpEntry.objects.count(), 1)
        self.assertEqual(HelpEntry.objects.get(pk=entry_id).db_entrytext, MAIN_TEXT)

    def test_nothing_is_deleted_from_the_web_by_anyone(self) -> None:
        entry_id = self.write_beginnings()
        for account in (self.staff, self.player):
            response = self.api(account).delete(f"{ENTRIES}{entry_id}/")
            self.assertIn(
                response.status_code,
                {status.HTTP_403_FORBIDDEN, status.HTTP_405_METHOD_NOT_ALLOWED},
            )
        self.assertTrue(HelpEntry.objects.filter(pk=entry_id).exists())
