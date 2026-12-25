"""A covenant's story, the GMs who run it, and what its players read about it (#5833).

Hobb runs the story and Marrow is its second GM. Ysmay's character is sworn to the covenant
and sits at Hobb's table. Dov is a guest with a character and no seat. Each test takes the
requests the pages send and reads what the server answers.

Expected values come from the table in #5833.
"""

from __future__ import annotations

import json

from django.db import connection
from django.test import tag
from django.test.utils import CaptureQueriesContext
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from integration_tests.harness import JourneyCase
from world.covenants.constants import BattleBinding, CovenantType
from world.covenants.factories import CharacterCovenantRoleFactory, CovenantFactory
from world.covenants.models import Covenant
from world.covenants.services import dissolve_covenant, leave_covenant
from world.game_clock.factories import GameClockFactory
from world.gm.factories import GMProfileFactory, GMTableFactory
from world.gm.models import GMTable
from world.gm.services import join_table, leave_table
from world.narrative.models import NarrativeMessageDelivery
from world.narrative.services import send_narrative_message
from world.stories.constants import BeatOutcome, BeatVisibility, StoryOwner
from world.stories.factories import (
    BeatCompletionFactory,
    BeatFactory,
    ChapterFactory,
    EpisodeFactory,
    EpisodeResolutionFactory,
    GroupStoryProgressFactory,
    StoryFactory,
    StoryParticipationFactory,
)
from world.stories.models import Story, StoryNote
from world.stories.types import StoryPrivacy

MESSAGES = "/api/narrative/my-messages/"
GEMITS = "/api/narrative/gemits/"
NOTES = "/api/story-notes/"
NO_ACCESS = {"detail": "You do not have access to this story's log."}


class ACovenantsStoryAndItsReaders(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        GameClockFactory()
        room = cls.make_room("The Lantern")
        hobb = cls.make_player("Hobb", room=room)
        marrow = cls.make_player("Marrow", room=room)
        ysmay = cls.make_player("Ysmay", room=room)
        wren = cls.make_player("Wren", room=room)
        dov = cls.make_player("Dov", room=room)
        lead = GMProfileFactory(account=cls.account_of(hobb))
        second = GMProfileFactory(account=cls.account_of(marrow))
        table = GMTableFactory(gm=lead, name="The Long Table")
        covenant = CovenantFactory(name="The Ashen Vow")
        story = StoryFactory(
            title="The Lamp Oil",
            owner=StoryOwner.GROUP,
            covenant=covenant,
            primary_table=table,
            privacy=StoryPrivacy.PRIVATE,
        )
        story.active_gms.add(second)
        for member in (ysmay, wren):
            CharacterCovenantRoleFactory(character_sheet=member.sheet_data, covenant=covenant)
        join_table(table, ysmay.sheet_data.primary_persona)
        wren_seat = join_table(table, wren.sheet_data.primary_persona)
        GroupStoryProgressFactory(story=story, gm_table=table)

        episode = EpisodeFactory(chapter=ChapterFactory(story=story))
        for visibility, hint in (
            (BeatVisibility.HINTED, "<open hint>"),
            (BeatVisibility.SECRET, "<secret hint>"),
        ):
            beat = BeatFactory(
                episode=episode,
                visibility=visibility,
                player_hint=hint,
                player_resolution_text=f"<done: {visibility}>",
                internal_description="<for the GMs>",
                outcome=BeatOutcome.SUCCESS,
            )
            BeatCompletionFactory(
                beat=beat, character_sheet=None, gm_table=table, gm_notes="<GM margin>"
            )
        EpisodeResolutionFactory(
            episode=episode, character_sheet=None, gm_table=table, gm_notes="<GM margin>"
        )
        # A second table ran this story once and stopped. None of it is this table's.
        other = GMTableFactory()
        GroupStoryProgressFactory(story=story, gm_table=other, is_active=False)
        BeatCompletionFactory(
            beat=BeatFactory(episode=episode, player_resolution_text="<the other table>"),
            character_sheet=None,
            gm_table=other,
        )
        leave_table(wren_seat)

        cls.hobb_pk, cls.marrow_pk, cls.ysmay_pk = hobb.pk, marrow.pk, ysmay.pk
        cls.wren_pk, cls.dov_pk = wren.pk, dov.pk
        cls.table_pk, cls.story_pk, cls.covenant_pk = table.pk, story.pk, covenant.pk
        flush_cache()

    # -- who is who ------------------------------------------------------------

    def who(self, pk: int) -> ObjectDB:
        return ObjectDB.objects.get(pk=pk)

    def account(self, pk: int) -> AccountDB:
        return self.account_of(self.who(pk))

    def story(self) -> Story:
        return Story.objects.get(pk=self.story_pk)

    def page(self, pk: int):
        return self.api_as(self.who(pk))

    def note_to_the_table(self) -> dict:
        sent = self.page(self.hobb_pk).post(
            f"/api/stories/{self.story_pk}/send-ooc/", {"body": "<No game.>"}, format="json"
        )
        self.assertEqual(sent.status_code, 201, sent.data)
        return sent.json()

    def messages(self, pk: int) -> list[dict]:
        sheet_id = self.who(pk).sheet_data.pk
        read = self.page(pk).get(MESSAGES, {"character_sheet": sheet_id})
        self.assertEqual(read.status_code, 200, read.data)
        return read.json()["results"]

    def log(self, pk: int):
        return self.page(pk).get(f"/api/stories/{self.story_pk}/log/")

    def end_the_story(self) -> None:
        ended = self.page(self.hobb_pk).post(f"/api/stories/{self.story_pk}/complete/")
        self.assertEqual(ended.status_code, 200, ended.data)

    def assert_no_account(self, answer: object, pk: int) -> None:
        account = self.account(pk)
        self.assertNotIn(account.username, json.dumps(answer))
        self.assertNotIn("sender_account", json.dumps(answer))

    # -- the sender --------------------------------------------------------------

    @tag("regression")
    def test_a_member_is_told_that_a_person_or_the_game_sent_a_message(self) -> None:
        """Regression for #5833. The server sent the GM's account number with each message."""
        answered = self.note_to_the_table()
        ysmay = self.who(self.ysmay_pk).sheet_data
        self.send_from_the_game(ysmay)

        rows = self.messages(self.ysmay_pk)

        self.assertEqual(
            {row["message"]["body"]: row["message"].get("sent_by_person") for row in rows},
            {"<No game.>": True, "<The tide turns.>": False},
        )
        self.assert_no_account(rows, self.hobb_pk)
        self.assert_no_account(answered, self.hobb_pk)
        self.assertIs(answered.get("sent_by_person"), True)

    @tag("regression")
    def test_a_player_who_offers_a_story_does_not_sign_the_notice_as_a_gm(self) -> None:
        """Regression for #5833. The GM who is offered a story read "GM" on the notice."""
        ysmay = self.who(self.ysmay_pk).sheet_data
        own = StoryFactory(
            title="Salt",
            owner=StoryOwner.CHARACTER,
            character_sheet=ysmay,
            primary_table=None,
        )
        own.owners.add(self.account(self.ysmay_pk))
        lead = GMTable.objects.get(pk=self.table_pk).gm
        offered = self.page(self.ysmay_pk).post(
            f"/api/stories/{own.pk}/offer-to-gm/", {"gm_profile_id": lead.pk}, format="json"
        )
        self.assertEqual(offered.status_code, 201, offered.content)

        (row,) = self.messages(self.hobb_pk)

        self.assertIn("A player has offered you their story 'Salt'", row["message"]["body"])
        self.assertIs(row["message"]["sent_by_person"], False)

    def send_from_the_game(self, sheet: object) -> None:
        send_narrative_message(recipients=[sheet], body="<The tide turns.>", category="system")

    @tag("regression")
    def test_a_gemit_names_no_account(self) -> None:
        """Regression for #5833. The gemit list sent the sender's account number."""
        self.sign_in_staff()
        sent = self.client.post(
            GEMITS, {"body": "<The bells ring.>"}, content_type="application/json"
        )
        self.assertEqual(sent.status_code, 201, sent.content)

        listed = self.page(self.ysmay_pk).get(GEMITS).json()

        self.assertNotIn("sender_account", sent.json())
        self.assertNotIn("sender_account", listed["results"][0])

    # -- the story link ----------------------------------------------------------

    @tag("regression")
    def test_the_link_is_offered_only_to_a_reader_of_the_story(self) -> None:
        """Regression for #5833. The page had nothing to decide the link with."""
        self.note_to_the_table()
        ysmay = self.who(self.ysmay_pk).sheet_data
        closed = StoryFactory(title="Behind a door", privacy=StoryPrivacy.PRIVATE)
        send_narrative_message(
            recipients=[ysmay], body="<a rumour>", category="story", related_story=closed
        )
        send_narrative_message(recipients=[ysmay], body="<no story>", category="system")

        rows = self.messages(self.ysmay_pk)

        offered = {row["message"]["body"]: row.get("can_open_story") for row in rows}
        self.assertEqual(offered, {"<No game.>": True, "<a rumour>": False, "<no story>": False})
        # The link goes where it says: the story page's own request.
        self.assertEqual(
            self.page(self.ysmay_pk).get(f"/api/stories/{self.story_pk}/").status_code, 200
        )
        self.assertIn(
            self.page(self.ysmay_pk).get(f"/api/stories/{closed.pk}/").status_code, (403, 404)
        )
        row = next(row for row in rows if row["message"]["body"] == "<No game.>")
        # A tab left open on a character she no longer plays is refused, and marks nothing.
        tab = self.page(self.ysmay_pk)
        tab.credentials(HTTP_X_CHARACTER_ID="999999")
        stale = tab.post(f"/api/narrative/deliveries/{row['id']}/acknowledge/")
        self.assertEqual(stale.status_code, 403, stale.data)
        self.assertIsNone(NarrativeMessageDelivery.objects.get(pk=row["id"]).acknowledged_at)
        # The answer to "Acknowledge" says the same as the list.
        seen = self.page(self.ysmay_pk).post(f"/api/narrative/deliveries/{row['id']}/acknowledge/")
        self.assertIs(seen.json().get("can_open_story"), True)

    # -- GM notes ----------------------------------------------------------------

    @tag("regression")
    def test_a_gm_reads_each_note_signed_with_the_account_name(self) -> None:
        """Regression for #5833. Each note was signed with an account number."""
        written = self.page(self.marrow_pk).post(
            NOTES, {"story": self.story_pk, "body": "<The oil is salted.>"}, format="json"
        )
        self.assertEqual(written.status_code, 201, written.data)
        # An owner who is a player writes one too. Their account name is not sent.
        self.story().owners.add(self.account(self.ysmay_pk))
        self.story().invalidate_owner_cache()
        StoryNote.objects.create(
            story=self.story(), author_account=self.account(self.ysmay_pk), body="<Mine.>"
        )

        rows = self.page(self.hobb_pk).get(NOTES, {"story": self.story_pk}).json()["results"]

        self.assertEqual(
            {row["body"]: row.get("author_name") for row in rows},
            {
                "<The oil is salted.>": self.account(self.marrow_pk).username,
                "<Mine.>": "Story owner",
            },
        )
        self.assertNotIn("author_account", rows[0])
        self.assertNotIn(self.account(self.ysmay_pk).username, json.dumps(rows))
        # Two more by a GM who owns the story too are read with as many queries. The first
        # list only fills the caches.
        self.story().owners.add(self.account(self.marrow_pk))
        self.story().invalidate_owner_cache()
        asked = []
        for more in (1, 0, 2):
            for _ in range(more):
                StoryNote.objects.create(
                    story=self.story(), author_account=self.account(self.marrow_pk), body="<More.>"
                )
            with CaptureQueriesContext(connection) as queries:
                listed = self.page(self.hobb_pk).get(NOTES, {"story": self.story_pk}).json()
            asked.append(len(queries))
        self.assertEqual(asked[1], asked[2])
        names = [row["author_name"] for row in listed["results"] if row["body"] == "<More.>"]
        self.assertEqual(names, [self.account(self.marrow_pk).username] * 3)

    # -- the log of an ended story -------------------------------------------------

    @tag("regression")
    def test_a_member_reads_the_log_after_the_story_ends(self) -> None:
        """Regression for #5833. An ended story's log was closed to its members."""
        before = self.log(self.ysmay_pk)
        self.assertEqual(before.status_code, 200, before.data)
        self.end_the_story()

        after = self.log(self.ysmay_pk)

        self.assertEqual(after.status_code, 200, after.data)
        self.assertEqual(after.json(), before.json())
        read = json.dumps(after.json())
        for gm_only in ("<for the GMs>", "<GM margin>", "<secret hint>", "<the other table>"):
            self.assertNotIn(gm_only, read)
        self.assertIn("<open hint>", read)
        # Who could not read it on the last day still cannot.
        for stranger in (self.wren_pk, self.dov_pk):
            refused = self.log(stranger)
            self.assertIn(refused.status_code, (403, 404), refused.content)

    @tag("regression")
    def test_a_member_who_leaves_the_table_after_the_end_loses_the_log(self) -> None:
        """Regression for #5833. A seat is what opens the log, before the end and after it.
        Ysmay also takes part in the story, so the story itself stays theirs to open."""
        StoryParticipationFactory(story=self.story(), character=self.who(self.ysmay_pk).sheet_data)
        self.end_the_story()
        self.assertEqual(self.log(self.ysmay_pk).status_code, 200)
        seat = GMTable.objects.get(pk=self.table_pk).memberships.get(
            persona__character_sheet=self.who(self.ysmay_pk).sheet_data
        )
        leave_table(seat)

        refused = self.log(self.ysmay_pk)

        self.assertEqual((refused.status_code, refused.json()), (403, NO_ACCESS))

    @tag("regression")
    def test_a_war_covenant_that_ends_with_its_story_keeps_the_log(self) -> None:
        """Regression for #5833. Ending a campaign's story dissolves its covenant, and the
        members could then open neither the story nor its log."""
        covenant = Covenant.objects.get(pk=self.covenant_pk)
        covenant.covenant_type = CovenantType.BATTLE
        covenant.battle_binding = BattleBinding.CAMPAIGN
        covenant.campaign_story = self.story()
        covenant.save()
        before = self.log(self.ysmay_pk)
        self.end_the_story()
        self.assertIsNotNone(Covenant.objects.get(pk=self.covenant_pk).dissolved_at)

        after = self.log(self.ysmay_pk)

        self.assertEqual(after.status_code, 200, after.content)
        self.assertEqual(after.json(), before.json())
        self.assertIn(self.log(self.dov_pk).status_code, (403, 404))

    @tag("regression")
    def test_a_member_who_quits_after_the_end_does_not_get_the_story_back(self) -> None:
        """Regression for #5833. Only the dissolution that ends a war covenant's own story
        keeps its members in; dissolving a standing covenant later lets nobody back."""
        self.end_the_story()
        covenant = Covenant.objects.get(pk=self.covenant_pk)
        ysmay = self.who(self.ysmay_pk).sheet_data
        leave_covenant(membership=covenant.memberships.get(character_sheet=ysmay, left_at=None))
        self.assertIn(self.log(self.ysmay_pk).status_code, (403, 404))

        dissolve_covenant(covenant=covenant)

        refused = self.log(self.ysmay_pk)
        self.assertIn(refused.status_code, (403, 404), refused.content)

    # -- a page that is not found ---------------------------------------------------

    @tag("regression")
    def test_a_page_that_is_not_found_says_so_in_plain_words(self) -> None:
        """Regression for #5833. A guest read the name of a model in the framework's words."""
        dov = self.page(self.dov_pk)

        table = dov.get(f"/api/gm/tables/{self.table_pk}/")
        no_story = dov.get("/api/stories/999999/")

        self.assertEqual((table.status_code, table.json()), (404, {"detail": "Not found."}))
        self.assertEqual((no_story.status_code, no_story.json()), (404, {"detail": "Not found."}))
        # A sentence our own code wrote is left as it is.
        ours = dov.get("/api/missions/journal/999999/beat/")
        self.assertEqual((ours.status_code, ours.json()), (404, {"detail": "No such mission."}))
