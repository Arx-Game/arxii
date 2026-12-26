"""Three small faults around stories and writing, each at the request that showed it.

Ysmay's character is sworn to a covenant and sits at Hobb's table, where Hobb runs the
covenant's story. Ysmay also writes a journal that Dov answers, and Ysmay mutes Dov.
"""

from __future__ import annotations

from django.db import connection
from django.test import tag
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from actions.models import ConsequencePool
from integration_tests.harness import JourneyCase
from world.covenants.factories import CharacterCovenantRoleFactory, CovenantFactory
from world.game_clock.factories import GameClockFactory
from world.gm.factories import GMProfileFactory, GMTableFactory
from world.gm.services import join_table
from world.stories.constants import StoryOwner
from world.stories.factories import (
    ChapterFactory,
    EpisodeFactory,
    GroupStoryProgressFactory,
    StoryFactory,
)
from world.stories.models import GroupStoryProgress
from world.stories.types import StoryPrivacy

ENTRIES = "/api/journals/entries/"
MY_STORIES = "/api/stories/my-active/"


class SmallStoryRepairs(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        GameClockFactory()
        room = cls.make_room("The Lantern")
        hobb = cls.make_player("Hobb", room=room)
        ysmay = cls.make_player("Ysmay", room=room)
        dov = cls.make_player("Dov", room=room)
        marrow = cls.make_player("Marrow", room=room)
        table = GMTableFactory(gm=GMProfileFactory(account=cls.account_of(hobb)))
        other = GMTableFactory(gm=GMProfileFactory(account=cls.account_of(marrow)))
        covenant = CovenantFactory(name="The Ashen Vow")
        story = StoryFactory(
            title="The Lamp Oil",
            owner=StoryOwner.GROUP,
            covenant=covenant,
            primary_table=table,
            privacy=StoryPrivacy.PRIVATE,
        )
        CharacterCovenantRoleFactory(character_sheet=ysmay.sheet_data, covenant=covenant)
        join_table(table, ysmay.sheet_data.primary_persona)
        join_table(other, ysmay.sheet_data.primary_persona)
        episode = EpisodeFactory(chapter=ChapterFactory(story=story))
        GroupStoryProgressFactory(story=story, gm_table=table, current_episode=episode)

        cls.hobb_pk, cls.ysmay_pk, cls.dov_pk = hobb.pk, ysmay.pk, dov.pk
        cls.marrow_pk = marrow.pk
        cls.table_pk, cls.other_pk, cls.story_pk = table.pk, other.pk, story.pk
        cls.episode_pk = episode.pk
        cls.dov_persona_pk = dov.sheet_data.primary_persona.pk
        flush_cache()

    def who(self, pk: int) -> ObjectDB:
        return ObjectDB.objects.get(pk=pk)

    def page(self, pk: int):
        return self.api_as(self.who(pk))

    # -- an edited journal entry -----------------------------------------------

    @tag("regression")
    def test_an_edit_answers_without_the_replies_of_somebody_the_writer_muted(self) -> None:
        """Regression for the edit reply that listed a muted player's answers."""
        written = self.page(self.ysmay_pk).post(
            ENTRIES,
            {"title": "The quay", "body": "The cog is in.", "is_public": True},
            format="json",
        )
        self.assertEqual(written.status_code, 201, written.data)
        entry = f"{ENTRIES}{written.data['id']}/"
        for pk, title in ((self.dov_pk, "From Dov"), (self.hobb_pk, "From Hobb")):
            answered = self.page(pk).post(
                f"{entry}respond/",
                {"title": title, "body": "Well said.", "response_type": "praise"},
                format="json",
            )
            self.assertEqual(answered.status_code, 201, answered.data)
        muted = self.page(self.ysmay_pk).post(
            "/api/mutes/",
            {
                "muted_persona": self.dov_persona_pk,
                "mute_ic": True,
                "mute_ooc": True,
                "account_level": True,
            },
            format="json",
        )
        self.assertEqual(muted.status_code, 201, muted.data)

        edited = self.page(self.ysmay_pk).patch(entry, {"body": "The cog is out."}, format="json")

        self.assertEqual(edited.status_code, 200, edited.data)
        self.assertEqual([row["title"] for row in edited.data["responses"]], ["From Hobb"])

    # -- a covenant's story taken from a table ---------------------------------

    def titles_of_my_stories(self) -> list[str]:
        read = self.page(self.ysmay_pk).get(MY_STORIES)
        self.assertEqual(read.status_code, 200, read.data)
        return [row["story_title"] for row in read.data["group_stories"]]

    def take_from_the_table(self) -> None:
        taken = self.page(self.hobb_pk).post(f"/api/stories/{self.story_pk}/detach-from-table/")
        self.assertEqual(taken.status_code, 200, taken.data)

    def give_to_a_table(self, table_pk: int) -> None:
        """Staff assign the story; the test has signed them in."""
        given = self.client.post(
            f"/api/stories/{self.story_pk}/assign-to-table/",
            {"table": table_pk},
            content_type="application/json",
        )
        self.assertEqual(given.status_code, 200, given.content)

    def running_at(self) -> list[tuple[int, int]]:
        return [
            (run.gm_table_id, run.current_episode_id)
            for run in GroupStoryProgress.objects.filter(story_id=self.story_pk, is_active=True)
        ]

    @tag("regression")
    def test_a_story_taken_from_a_table_stops_running_there(self) -> None:
        """Regression for a covenant story that stayed in its members' active stories."""
        self.assertEqual(self.titles_of_my_stories(), ["The Lamp Oil"])

        self.take_from_the_table()

        self.assertEqual(self.titles_of_my_stories(), [])
        self.assertEqual(self.running_at(), [])

    @tag("regression")
    def test_the_next_table_takes_the_story_up_on_the_same_episode(self) -> None:
        """Regression for a run that stayed at the table the story was taken from."""
        self.sign_in_staff()
        self.take_from_the_table()

        self.give_to_a_table(self.other_pk)

        self.assertEqual(self.running_at(), [(self.other_pk, self.episode_pk)])
        self.assertEqual(self.titles_of_my_stories(), ["The Lamp Oil"])

    @tag("regression")
    def test_a_story_moved_to_another_table_and_back_runs_at_one_table(self) -> None:
        """Regression for a moved story whose run stayed at its old table."""
        self.sign_in_staff()
        self.give_to_a_table(self.other_pk)
        self.assertEqual(self.running_at(), [(self.other_pk, self.episode_pk)])

        self.give_to_a_table(self.table_pk)

        self.assertEqual(self.running_at(), [(self.table_pk, self.episode_pk)])

    def test_a_story_concluded_with_no_table_does_not_stay_unfinished(self) -> None:
        """A stopped run is unfinished, so concluding its story still forecloses it."""
        self.take_from_the_table()
        self.sign_in_staff()

        ended = self.client.post(f"/api/stories/{self.story_pk}/complete/")

        self.assertEqual(ended.status_code, 200, ended.content)
        self.assertEqual(
            [run.status for run in GroupStoryProgress.objects.filter(story_id=self.story_pk)],
            ["foreclosed"],
        )

    # -- the order of a pool's consequences ------------------------------------

    @tag("regression")
    def test_a_pool_reads_its_consequences_in_the_order_they_were_added(self) -> None:
        """Regression for a pool whose rows came back in whatever order the database chose."""
        parent = ConsequencePoolFactory()
        child = ConsequencePoolFactory(parent=parent)
        rows = [ConsequencePoolEntryFactory(pool=pool) for pool in (parent, parent, child, child)]
        added = [row.consequence_id for row in rows]
        # An edited row is stored anew, and an unordered read then gives it last.
        for first in (rows[0], rows[2]):
            first.weight_override = 5
            first.save(update_fields=["weight_override"])
            first.consequence.save(update_fields=["label"])
        flush_cache()
        # Index scans off for this test's transaction, so the read follows the stored order.
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL enable_indexscan = off")
            cursor.execute("SET LOCAL enable_bitmapscan = off")

        read = ConsequencePool.objects.get(pk=child.pk).cached_consequences

        self.assertEqual([weighted.consequence.pk for weighted in read], added)
