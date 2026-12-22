"""Journal entries about a like or a struggle: the service, the delete rule and the
endpoints (#5381, owner ruling 2026-12-06).

Runs on the SQLite tier: the journey that types the same lines
(``integration_tests/test_likes_struggles_and_rumors_journeys.py``) is PostgreSQL-only.
The rule the entries share with goal entries (one weekly cap, at most one subject) is the
property in ``integration_tests/fuzz/test_personal_journal_properties.py``.
"""

from django.core.exceptions import ValidationError
from django.db.models import RestrictedError
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.goals.factories import CharacterGoalFactory, GoalJournalFactory
from world.goals.models import GoalJournal
from world.goals.services import log_goal_progress
from world.progression.models import XPTransaction
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory
from world.quirks.models import Quirk, QuirkJournalLink
from world.quirks.services import delete_quirk, entry_has_record, log_quirk_entry, reveries_held
from world.quirks.types import QuirkError
from world.stories.tests.played_by import play_as

URL = "/api/quirks/journals/"


class WritingAboutAQuirk(TestCase):
    def setUp(self) -> None:
        self.account = AccountFactory()
        self.sheet = CharacterSheetFactory()
        play_as(self.account, self.sheet)
        self.like = QuirkFactory(character=self.sheet, kind=QuirkKind.LIKE, name="Being admired")

    def _write(self, title: str = "A room that turned") -> GoalJournal:
        return log_quirk_entry(
            character=self.sheet, quirk=self.like, title=title, content="They all looked."
        )

    def test_the_entry_is_a_goal_journal_entry_linked_to_the_quirk(self) -> None:
        journal = self._write()
        self.assertEqual(
            (journal.character_id, journal.goal_id, journal.title, journal.is_public),
            (self.sheet.pk, None, "A room that turned", False),
        )
        self.assertEqual(QuirkJournalLink.objects.get(journal=journal).quirk_id, self.like.pk)
        # There is one journal: the entry is among the character's journal entries.
        self.assertEqual(GoalJournal.objects.filter(character=self.sheet).count(), 1)

    def test_it_is_paid_from_the_same_weekly_cap_as_goal_entries(self) -> None:
        goal = CharacterGoalFactory(character=self.sheet)
        for number in range(2):
            log_goal_progress(character=self.sheet, goal=goal, title=f"Goal {number}", content="x")
        third, fourth = self._write("Third"), self._write("Fourth")
        self.assertEqual((third.xp_awarded, fourth.xp_awarded), (1, 0))
        # Its line in the XP record names no quirk: staff read that record.
        self.assertTrue(
            XPTransaction.objects.filter(
                account=self.account, description="Journal entry: Third"
            ).exists()
        )

    def test_it_earns_no_reverie(self) -> None:
        self._write()
        self.assertEqual(reveries_held(self.sheet), 0)

    def test_another_characters_quirk_is_refused_and_nothing_is_written(self) -> None:
        theirs = QuirkFactory()
        with self.assertRaises(QuirkError):
            log_quirk_entry(character=self.sheet, quirk=theirs, title="Mine now", content="x")
        self.assertFalse(GoalJournal.objects.exists())
        self.assertFalse(QuirkJournalLink.objects.exists())

    def test_a_quirk_with_an_entry_about_it_is_never_deleted(self) -> None:
        journal = self._write()
        self.assertTrue(entry_has_record(self.like))
        with self.assertRaises(QuirkError):
            delete_quirk(self.like)
        # The database holds the rule too, for a delete that skips the service.
        with self.assertRaises(RestrictedError):
            self.like.delete()
        self.assertTrue(Quirk.objects.filter(pk=self.like.pk).exists())
        # Deleting the entry takes the link with it, and the quirk has no record again.
        journal.delete()
        self.assertFalse(QuirkJournalLink.objects.exists())
        self.assertFalse(entry_has_record(self.like))
        delete_quirk(self.like)
        self.assertFalse(Quirk.objects.filter(pk=self.like.pk).exists())

    def test_a_link_cannot_be_put_on_an_entry_that_names_a_goal(self) -> None:
        goal = CharacterGoalFactory(character=self.sheet)
        about_goal = GoalJournalFactory(character=self.sheet, goal=goal)
        with self.assertRaises(ValidationError):
            QuirkJournalLink(journal=about_goal, quirk=self.like).full_clean()
        # Nor on another character's entry.
        with self.assertRaises(ValidationError):
            QuirkJournalLink(journal=GoalJournalFactory(), quirk=self.like).full_clean()


class QuirkJournalEndpoints(TestCase):
    def setUp(self) -> None:
        self.account = AccountFactory()
        self.sheet = CharacterSheetFactory()
        play_as(self.account, self.sheet)
        self.client = APIClient()
        self.client.force_authenticate(user=self.account)
        self.query = f"?character_sheet={self.sheet.pk}"
        self.like = QuirkFactory(character=self.sheet, kind=QuirkKind.LIKE, name="Being admired")
        self.struggle = QuirkFactory(character=self.sheet, kind=QuirkKind.STRUGGLE, name="Flattery")

    def _post(self, **data: object):
        return self.client.post(f"{URL}{self.query}", data, format="json")

    def _list(self, query: str = ""):
        # ``query`` is a filter such as ``?quirk=3``; the sheet joins it.
        joined = f"{self.query}&{query.removeprefix('?')}" if query else self.query
        return self.client.get(f"{URL}{joined}")

    def test_an_entry_is_written_and_read_back_under_its_quirk(self) -> None:
        created = self._post(
            quirk=self.like.pk, title="A room that turned", content="They all looked."
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
        self.assertEqual(
            {key: created.data[key] for key in created.data if key not in ("id", "created_at")},
            {
                "quirk": self.like.pk,
                "quirk_name": "Being admired",
                "quirk_kind": "like",
                "title": "A room that turned",
                "content": "They all looked.",
                "is_public": False,
                "xp_awarded": 1,
            },
        )
        self._post(quirk=self.struggle.pk, title="Won over again", content="x", is_public=True)
        # An entry about a goal, and one about nothing, are not in this list.
        goal = CharacterGoalFactory(character=self.sheet)
        log_goal_progress(character=self.sheet, goal=goal, title="A step", content="x")
        log_goal_progress(character=self.sheet, goal=None, title="Idle", content="x")

        everything = self._list()
        self.assertEqual(everything.status_code, status.HTTP_200_OK)
        self.assertEqual(everything.data["count"], 2)
        # Newest first.
        self.assertEqual(
            [row["title"] for row in everything.data["results"]],
            ["Won over again", "A room that turned"],
        )
        about_the_like = self._list(f"?quirk={self.like.pk}")
        self.assertEqual(
            [row["title"] for row in about_the_like.data["results"]], ["A room that turned"]
        )
        struggles = self._list("?kind=struggle")
        self.assertEqual(
            [(row["title"], row["is_public"]) for row in struggles.data["results"]],
            [("Won over again", True)],
        )

    def test_the_goal_journal_list_narrows_to_one_goal(self) -> None:
        first = CharacterGoalFactory(character=self.sheet)
        second = CharacterGoalFactory(character=self.sheet)
        log_goal_progress(character=self.sheet, goal=first, title="On the first", content="x")
        log_goal_progress(character=self.sheet, goal=second, title="On the second", content="x")
        response = self.client.get(f"/api/goals/journals/{self.query}&goal={second.pk}")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual([row["title"] for row in response.data], ["On the second"])

    def test_what_the_endpoints_refuse(self) -> None:
        self.assertEqual(
            self._post(quirk=self.like.pk, title="", content="x").status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            self._post(title="No quirk", content="x").status_code, status.HTTP_400_BAD_REQUEST
        )
        # Another character's quirk is an unknown id.
        theirs = QuirkFactory()
        refused = self._post(quirk=theirs.pk, title="Mine now", content="x")
        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(GoalJournal.objects.exists())

    def test_nobody_reads_or_writes_another_characters_entries_here(self) -> None:
        log_quirk_entry(character=self.sheet, quirk=self.like, title="Hers", content="x")
        stranger = AccountFactory()
        other_sheet = CharacterSheetFactory()
        play_as(stranger, other_sheet)
        client = APIClient()
        client.force_authenticate(user=stranger)

        # Naming a character the account does not play reads nothing and writes nothing.
        listed = client.get(f"{URL}{self.query}")
        self.assertEqual(listed.status_code, status.HTTP_404_NOT_FOUND)
        written = client.post(
            f"{URL}{self.query}",
            {"quirk": self.like.pk, "title": "Theirs", "content": "x"},
            format="json",
        )
        self.assertEqual(written.status_code, status.HTTP_404_NOT_FOUND)
        # As their own character they read their own entries, of which there are none.
        own = client.get(URL, {"character_sheet": other_sheet.pk})
        self.assertEqual(own.data["count"], 0)
        self.assertEqual(GoalJournal.objects.count(), 1)

    def test_the_entries_need_a_logged_in_player(self) -> None:
        self.assertIn(
            APIClient().get(URL).status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )
