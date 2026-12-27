"""Journeys: writing and reading journals on the web page (#3941).

Ysmay writes, corrects and settles who may answer her; Hobb opens the Reading Room, searches
it and sees what is new since his last visit. The telnet lines are ``KeepingAJournal`` in
``test_earning_your_keep_journeys.py``; what a week pays and who may answer in anger are
properties in ``fuzz/test_journal_reward_properties.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime

from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.models import CharacterSheet
from world.character_sheets.types import LifecycleState
from world.conditions.factories import ConditionInstanceFactory, UnconsciousConditionFactory
from world.game_clock.factories import GameClockFactory
from world.journals.constants import JournalKind
from world.journals.factories import JournalEntryFactory
from world.journals.models import JournalEntry
from world.roster.services.activity import set_lifecycle_state

URL = "/api/journals/entries/"


class TheReadingRoom(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        lantern = cls.make_room("The Lantern")
        cls.people_ids = [
            lantern.pk,
            *(cls.make_player(name, room=lantern).pk for name in ("Ysmay", "Hobb")),
        ]
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.lantern, self.ysmay, self.hobb = (
            ObjectDB.objects.get(pk=pk) for pk in self.people_ids
        )
        self.writer = self.api(self.account_of(self.ysmay))
        self.reader = self.api(self.account_of(self.hobb))

    def write(self, title: str, **fields: object) -> dict:
        response = self.writer.post(
            URL, {"title": title, "body": "b", "is_public": True} | fields, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def titles(self, **query: object) -> list[str]:
        response = self.reader.get(URL, query)
        self.assertEqual(response.status_code, 200, response.content)
        return sorted(row["title"] for row in response.json()["results"])

    def test_an_entry_is_written_about_someone_and_dated(self) -> None:
        unclocked = self.write("Before the clock")
        self.assertIsNone(unclocked["ic_timestamp_display"])
        GameClockFactory(anchor_ic_time=datetime(1012, 1, 14, 20, 0, tzinfo=UTC), paused=True)
        entry = self.write(
            "A Quarrel", body="He was late.", tags=["court"], about=self.hobb.sheet_data.pk
        )
        self.assertEqual(entry["ic_timestamp_display"], "Dreaming 14 (1/14/1012)")
        self.assertEqual([tag["name"] for tag in entry["tags"]], ["court"])
        self.assertEqual(entry["about"], self.hobb.sheet_data.pk)
        self.assertEqual(entry["kind"], JournalKind.ENTRY)

    def test_an_entry_is_corrected_by_its_writer_alone(self) -> None:
        entry = self.write("A Quarrel", body="He was late.", about=self.hobb.sheet_data.pk)
        row = f"{URL}{entry['id']}/"
        # Who it is about is not a correction; a changed word is.
        cleared = self.writer.patch(row, {"about": None}, format="json").json()
        self.assertIsNone(cleared["about"])
        self.assertIsNone(cleared["edited_at"])
        # Either the words or the title alone marks it as edited.
        other = f"{URL}{self.write('Another')['id']}/"
        reworded = self.writer.patch(other, {"body": "Never mind."}, format="json").json()
        self.assertEqual(reworded["body"], "Never mind.")
        self.assertIsNotNone(reworded["edited_at"])
        edited = self.writer.patch(row, {"title": "A Misunderstanding"}, format="json").json()
        self.assertEqual(edited["title"], "A Misunderstanding")
        self.assertIsNotNone(edited["edited_at"])
        self.assertEqual(self.reader.patch(row, {"title": "Mine"}, format="json").status_code, 404)

        read = self.reader.get(row).json()
        self.assertEqual((read["title"], read["body"]), ("A Misunderstanding", "He was late."))
        saved = JournalEntry.objects.filter(pk=entry["id"]).values_list("title", "about")
        self.assertEqual(saved.get(), ("A Misunderstanding", None))

    def test_an_answer_is_read_under_the_entry_and_never_reworded(self) -> None:
        self.telnet(self.ysmay, "journal/public write title=A Courtly Observation body=b")
        entry = {"id": JournalEntry.objects.get().pk}
        hidden = self.write("Secret Thoughts", is_public=False)
        praise = {"title": "Well said", "body": "I agree.", "response_type": "praise"}
        answered = self.reader.post(f"{URL}{entry['id']}/respond/", praise, format="json")
        self.assertEqual(answered.status_code, 201, answered.content)
        self.assertEqual(answered.json()["response_type"], "praise")
        for page, target in ((self.reader, hidden), (self.writer, entry)):
            refused = page.post(f"{URL}{target['id']}/respond/", praise, format="json")
            self.assertEqual(refused.status_code, 400)

        mine = self.writer.get(f"{URL}mine/").json()["results"]
        self.assertEqual(
            sorted(row["title"] for row in mine), ["A Courtly Observation", "Secret Thoughts"]
        )
        [answer] = self.writer.get(f"{URL}{entry['id']}/").json()["responses"]
        self.assertEqual(answer["title"], "Well said")
        rows = {row["title"]: row for row in self.reader.get(URL).json()["results"]}
        self.assertEqual(rows["A Courtly Observation"]["response_count"], 1)
        self.assertEqual(rows["A Courtly Observation"]["body"], "b")
        self.assertEqual(rows["A Courtly Observation"]["kind"], "entry")
        reworded = self.reader.patch(f"{URL}{answer['id']}/", {"body": "Or not."}, format="json")
        self.assertEqual(reworded.status_code, 400)
        self.assertEqual(JournalEntry.objects.get(pk=answer["id"]).body, "I agree.")

    def test_hobb_searches_the_room(self) -> None:
        self.write("About Hobb", about=self.hobb.sheet_data.pk, tags=["feud"])
        self.write("The Weather")
        hobbs = self.hobb.sheet_data
        JournalEntryFactory(author=hobbs, title="Notes", is_public=True)
        for kind in (JournalKind.FIRST_JOURNAL, JournalKind.APPLICATION, JournalKind.WHISPERS):
            JournalEntryFactory(author=hobbs, title=kind.value, is_public=True, kind=kind)
        JournalEntryFactory(
            author=hobbs, title="After my death", is_public=False, revealed_at=timezone.now()
        )
        introductions = ["application", "first_journal", "whispers"]
        for query, expected in (
            ({"writer": "ysm"}, ["About Hobb", "The Weather"]),
            ({"author": self.ysmay.sheet_data.pk}, ["About Hobb", "The Weather"]),
            ({"tag": "feud"}, ["About Hobb"]),
            ({"about": hobbs.pk}, ["About Hobb"]),
            ({"kind": "first_journal"}, ["first_journal"]),
            ({"kind": "introductions"}, introductions),
            ({"post_mortem": 1}, ["After my death"]),
        ):
            self.assertEqual(self.titles(**query), expected, query)
        [row] = self.reader.get(URL, {"tag": "feud"}).json()["results"]
        self.assertEqual(row["about_name"], "Hobb")
        self.assertEqual(row["about"], hobbs.pk)
        self.assertFalse(row["is_own"])
        self.assertFalse(row["can_retort"])  # no enemy of hers, and she lets only rivals

    def test_the_room_says_what_is_new_since_his_last_visit(self) -> None:
        self.write("Old news")
        # Looking without marking leaves no mark.
        self.assertIsNone(self.reader.get(URL, {"mark_visit": 0}).json()["visited_at"])
        first = self.reader.get(URL, {"mark_visit": 1}).json()
        self.assertIsNone(first["visited_at"])
        self.assertEqual(first["since_visit_count"], 1)

        self.assertEqual(self.reader.get(URL).json()["since_visit_count"], 0)
        self.write("Written since")
        second = self.reader.get(URL).json()
        self.assertEqual(second["since_visit_count"], 1)
        # The mark is when he came, which is before the new entry was written.
        self.assertEqual(self.titles(since=second["visited_at"]), ["Written since"])

    def test_she_settles_who_may_answer_and_what_is_read_after_her_death(self) -> None:
        url = f"{URL}disposition/"
        # Someone who has never posted reads the page too.
        self.assertEqual(self.writer.get(url).json()["posts_this_week"], 0)
        self.write("First of the week")
        settings = self.writer.get(url).json()
        self.assertEqual(
            settings,
            {
                "posthumous_journal_disposition": "reveal",
                "retort_consent": "rivals",
                "posts_this_week": 1,
                "rewarded_posts_per_week": 3,
            },
        )
        changed = self.writer.patch(url, {"retort_consent": "anyone"}, format="json").json()
        self.assertEqual(changed["retort_consent"], "anyone")
        self.assertEqual(changed["posthumous_journal_disposition"], "reveal")
        changed = self.writer.patch(url, {"disposition": "seal"}, format="json").json()
        self.assertEqual(changed["posthumous_journal_disposition"], "seal")
        for nonsense in ({"disposition": "burn"}, {"retort_consent": "everyone"}):
            refused = self.writer.patch(url, nonsense, format="json")
            self.assertEqual(refused.status_code, 400, nonsense)
        self.assertEqual(self.writer.get(url).json()["retort_consent"], "anyone")
        # Saved, and not only held by the sheet the server keeps in memory.
        saved = CharacterSheet.objects.filter(pk=self.ysmay.sheet_data.pk).values_list(
            "retort_consent", "posthumous_journal_disposition"
        )
        self.assertEqual(saved.get(), ("anyone", "seal"))

    def test_no_word_comes_from_a_cell_a_sickbed_a_grave_or_a_quiet_life(self) -> None:
        """An act away from the scene is refused by where the character is (#3412)."""
        sheet = self.ysmay.sheet_data
        entry = {"title": "Word from afar", "body": "b", "is_public": False}

        def refusal() -> str:
            response = self.writer.post(URL, entry, format="json")
            self.assertEqual(response.status_code, 400, response.content)
            return response.json()["detail"]

        for state, reason in (
            (
                LifecycleState.CAPTURED,
                "You are held captive. Word might be smuggled out by someone reaching you in "
                "the world.",
            ),
            (LifecycleState.DEAD, "The dead have no further word to send."),
            (LifecycleState.RETIRED, "You have stepped away from the story for now."),
        ):
            set_lifecycle_state(sheet, state)
            self.assertEqual(refusal(), reason)
        set_lifecycle_state(sheet, LifecycleState.ALIVE)
        fainted = ConditionInstanceFactory(
            target=self.ysmay, condition=UnconsciousConditionFactory()
        )
        self.assertEqual(refusal(), "You are unconscious. You might be reached through dreams.")
        self.assertFalse(JournalEntry.objects.exists())
        fainted.delete()
        self.write("Awake again")

    def test_the_room_needs_a_reader_and_the_desk_a_character(self) -> None:
        entry = {"title": "X", "body": "Y", "is_public": False}
        visitor = self.api()
        self.assertEqual(visitor.get(URL).status_code, 403)
        self.assertEqual(visitor.post(URL, entry, format="json").status_code, 403)
        characterless = self.api(AccountFactory())
        self.assertEqual(characterless.get(f"{URL}mine/").status_code, 404)
        self.assertEqual(characterless.post(URL, entry, format="json").status_code, 404)
        self.assertFalse(JournalEntry.objects.exists())
