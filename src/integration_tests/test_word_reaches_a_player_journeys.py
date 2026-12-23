"""Journeys for how the game's own words reach a player (#5697, group D).

A narrative message is told to whoever is in the game and waits for whoever is not. A story's
Lead GM can send one out of character. A player can silence a story or a whole kind of message:
that stops the line being pushed and nothing else, so it can still be read on the messages page.
The room's own atmosphere is one such kind, told as each part of the day begins.

The expected results come from the docstrings of ``world.narrative.services`` and
``world.narrative.ambient_texture``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from integration_tests.harness import JourneyCase
from world.game_clock.factories import GameClockFactory
from world.game_clock.models import GameClock, ScheduledTaskRecord
from world.gm.factories import GMProfileFactory, GMTableFactory
from world.narrative.ambient_texture import AMBIENT_TASK_KEY, roll_and_echo_ambient_texture
from world.narrative.constants import NarrativeCategory
from world.narrative.factories import AmbientEmitFactory
from world.narrative.models import NarrativeMessage, NarrativeMessageDelivery
from world.narrative.services import send_narrative_message
from world.stories.constants import StoryOwner
from world.stories.factories import StoryFactory
from world.stories.services.login import catch_up_character_stories

MESSAGES = "/api/narrative/my-messages/"


class _Tavern(JourneyCase):
    """Ysmay and Hobb are in the tavern, built once for the class."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        tavern = cls.make_room("The Tavern")
        cls.tavern_pk = tavern.pk
        cls.ysmay_pk, cls.hobb_pk = (
            cls.make_player(name, room=tavern).pk for name in ("Ysmay", "Hobb")
        )
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.tavern, self.ysmay, self.hobb = (
            ObjectDB.objects.get(pk=pk) for pk in (self.tavern_pk, self.ysmay_pk, self.hobb_pk)
        )
        self.watch(self.ysmay, self.hobb)

    def in_the_game(self, *characters: Any) -> None:
        for character in characters:
            self.connect_telnet(character)

    def page(self, character: Any) -> Any:
        return self.api(self.account_of(character))

    def read(self, character: Any, **filters: str) -> list[str]:
        """The bodies on ``character``'s messages page."""
        rows = self.page(character).get(MESSAGES, filters).data["results"]
        return [row["message"]["body"] for row in rows]


class BeingToldSomething(_Tavern):
    def tell(self, *characters: Any, body: str, category: str = NarrativeCategory.VISIONS, **more):
        return send_narrative_message(
            recipients=[c.sheet_data for c in characters], body=body, category=category, **more
        )

    def test_whoever_is_away_is_told_at_the_next_login_and_only_once(self) -> None:
        self.in_the_game(self.ysmay)
        self.tell(self.ysmay, self.hobb, body="<A bell tolls.>")

        self.assertTold(self.ysmay, "<A bell tolls.>")
        self.assertNotTold(self.hobb, "<A bell tolls.>")

        self.in_the_game(self.hobb)
        for _ in range(2):
            catch_up_character_stories(self.hobb)
            catch_up_character_stories(self.ysmay)
        self.assertEqual(self.said(self.hobb).count("<A bell tolls.>"), 1)
        self.assertEqual(self.said(self.ysmay).count("<A bell tolls.>"), 1)

    def test_a_message_is_read_by_kind_and_marked_read_once(self) -> None:
        self.tell(self.ysmay, body="<a vision>")
        self.tell(self.ysmay, body="<the rain>", category=NarrativeCategory.ATMOSPHERE)
        self.assertEqual(self.read(self.ysmay, category=NarrativeCategory.VISIONS), ["<a vision>"])

        delivery = NarrativeMessageDelivery.objects.get(message__body="<a vision>")
        address = f"/api/narrative/deliveries/{delivery.pk}/acknowledge/"
        self.assertEqual(self.page(self.ysmay).post(address).status_code, 200)
        delivery.refresh_from_db()
        read_at = delivery.acknowledged_at
        self.assertIsNotNone(read_at)
        self.assertEqual(self.page(self.ysmay).post(address).status_code, 200)
        delivery.refresh_from_db()
        self.assertEqual(delivery.acknowledged_at, read_at)

    def test_staff_may_mark_anyones_message_read(self) -> None:
        self.tell(self.ysmay, body="<a vision>")
        delivery = NarrativeMessageDelivery.objects.get()
        account = self.account_of(self.hobb)
        account.is_staff = True
        account.save(update_fields=["is_staff"])

        address = f"/api/narrative/deliveries/{delivery.pk}/acknowledge/"
        self.assertEqual(self.page(self.hobb).post(address).status_code, 200)

    def test_silencing_a_kind_of_message(self) -> None:
        self.in_the_game(self.ysmay, self.hobb)
        weather = NarrativeCategory.WEATHER
        mutes = "/api/narrative/category-mutes/"
        muted = self.page(self.ysmay).post(mutes, {"category": weather}, format="json")
        self.assertEqual(muted.status_code, 201, muted.data)
        for wrong in ({"category": weather}, {}, {"category": "not-a-category"}):
            refused = self.page(self.ysmay).post(mutes, wrong, format="json")
            self.assertEqual(refused.status_code, 400, wrong)

        self.tell(self.ysmay, self.hobb, body="<It rains.>", category=weather)
        self.tell(self.ysmay, body="<A hush.>", category=NarrativeCategory.ATMOSPHERE)
        self.assertNotTold(self.ysmay, "<It rains.>")
        self.assertTold(self.hobb, "<It rains.>")
        self.assertTold(self.ysmay, "<A hush.>")
        self.assertEqual(self.read(self.ysmay, category=weather), ["<It rains.>"])

        lifted = self.page(self.ysmay).delete(f"{mutes}{muted.data['id']}/")
        self.assertEqual(lifted.status_code, 204)
        self.tell(self.ysmay, body="<It pours.>", category=weather)
        self.assertTold(self.ysmay, "<It pours.>")

    def test_silencing_a_story(self) -> None:
        self.in_the_game(self.ysmay, self.hobb)
        loud, quiet = StoryFactory(), StoryFactory()
        mutes = "/api/narrative/story-mutes/"
        muted = self.page(self.ysmay).post(mutes, {"story": quiet.pk}, format="json")
        self.assertEqual(muted.status_code, 201, muted.data)
        for wrong in ({"story": quiet.pk}, {}):
            refused = self.page(self.ysmay).post(mutes, wrong, format="json")
            self.assertEqual(refused.status_code, 400, wrong)

        story = NarrativeCategory.STORY
        self.tell(self.ysmay, self.hobb, body="<quiet>", category=story, related_story=quiet)
        self.tell(self.ysmay, body="<loud>", category=story, related_story=loud)
        self.tell(self.ysmay, body="<no story>", category=NarrativeCategory.SYSTEM)
        self.assertNotTold(self.ysmay, "<quiet>")
        self.assertTold(self.hobb, "<quiet>")
        self.assertTold(self.ysmay, "<loud>")
        self.assertTold(self.ysmay, "<no story>")
        self.assertIn("<quiet>", self.read(self.ysmay))

        lifted = self.page(self.ysmay).delete(f"{mutes}{muted.data['id']}/")
        self.assertEqual(lifted.status_code, 204)
        self.tell(self.ysmay, body="<quiet no more>", category=story, related_story=quiet)
        self.assertTold(self.ysmay, "<quiet no more>")


class ANoteFromTheLeadGM(_Tavern):
    """Hobb runs the table that Ysmay's own story is played at."""

    def test_the_note_reaches_the_storys_player(self) -> None:
        self.in_the_game(self.ysmay)
        story = StoryFactory(
            owner=StoryOwner.CHARACTER,
            character_sheet=self.ysmay.sheet_data,
            primary_table=GMTableFactory(gm=GMProfileFactory(account=self.account_of(self.hobb))),
        )
        address = f"/api/stories/{story.pk}/send-ooc/"

        sent = self.page(self.hobb).post(
            address, {"body": "<No game this week.>", "ooc_note": "<She is ill.>"}, format="json"
        )
        self.assertEqual(sent.status_code, 201, sent.data)
        self.assertTold(self.ysmay, "<No game this week.>")
        self.assertNotTold(self.ysmay, "<She is ill.>")
        message = NarrativeMessage.objects.get(related_story=story)
        self.assertEqual(message.category, NarrativeCategory.STORY)
        self.assertEqual(message.ooc_note, "<She is ill.>")

        empty = self.page(self.hobb).post(address, {"body": ""}, format="json")
        self.assertEqual(empty.status_code, 400)
        # Staff may write to any story's players.
        account = self.account_of(self.make_player("Marrow", room=self.tavern))
        account.is_staff = True
        account.save(update_fields=["is_staff"])
        by_staff = self.api(account).post(address, {"body": "<From staff.>"}, format="json")
        self.assertEqual(by_staff.status_code, 201)
        self.assertTold(self.ysmay, "<From staff.>")


class TheRoomStirs(_Tavern):
    """The atmosphere of an occupied room, once as each part of the day begins."""

    def setUp(self) -> None:
        super().setUp()
        self.in_the_game(self.ysmay, self.hobb)
        GameClock.objects.all().delete()
        self.clock = GameClockFactory(time_ratio=0)
        self.players = [self.ysmay, self.hobb]

    def tick_at(self, hour: int) -> None:
        """One scheduler tick at ``hour`` of a spring day. The scheduler, not the task, records
        the run, so the tick records it here."""
        now = datetime(20, 4, 10, hour, 0, tzinfo=UTC)
        self.clock.anchor_ic_time = now
        self.clock.anchor_real_time = timezone.now()
        self.clock.save(update_fields=["anchor_ic_time", "anchor_real_time"])
        with patch("evennia.SESSION_HANDLER") as handler:
            handler.get_sessions.return_value = [
                *(MagicMock(puppet=player) for player in self.players),
                MagicMock(puppet=None),  # signed in, playing nobody
            ]
            roll_and_echo_ambient_texture()
        ScheduledTaskRecord.objects.update_or_create(
            task_key=AMBIENT_TASK_KEY, defaults={"last_ic_run_at": now}
        )

    def test_everyone_there_hears_it_once_in_each_part_of_the_day(self) -> None:
        AmbientEmitFactory(text="<The fire spits.>")
        self.make_room("The Empty Yard")

        def heard() -> list[int]:
            return [self.said(player).count("<The fire spits.>") for player in self.players]

        self.tick_at(12)
        self.assertEqual(heard(), [1, 1])
        # One message, for the one room with anybody in it.
        self.assertEqual(NarrativeMessage.objects.count(), 1)
        self.tick_at(13)
        self.assertEqual(heard(), [1, 1])
        self.tick_at(23)
        self.assertEqual(heard(), [2, 2])

    def test_nobody_in_the_game_and_nothing_is_said(self) -> None:
        AmbientEmitFactory(text="<The fire spits.>")
        self.players = []

        self.tick_at(12)

        self.assertFalse(NarrativeMessage.objects.exists())

    def test_a_player_who_silenced_the_atmosphere_can_still_read_it(self) -> None:
        AmbientEmitFactory(text="<The fire spits.>")
        self.page(self.ysmay).post(
            "/api/narrative/category-mutes/",
            {"category": NarrativeCategory.ATMOSPHERE},
            format="json",
        )

        self.tick_at(12)

        self.assertNotTold(self.ysmay, "<The fire spits.>")
        self.assertTold(self.hobb, "<The fire spits.>")
        self.assertEqual(self.read(self.ysmay), ["<The fire spits.>"])

    def test_a_line_just_told_waits_out_its_cooldown(self) -> None:
        line = AmbientEmitFactory(text="<The fire spits.>", cooldown_minutes=30)
        self.tick_at(12)
        self.tick_at(23)
        self.assertEqual(self.said(self.ysmay).count("<The fire spits.>"), 1)

        line.refresh_from_db()
        line.last_fired_at -= timedelta(minutes=30)
        line.save(update_fields=["last_fired_at"])
        self.tick_at(12)
        self.assertEqual(self.said(self.ysmay).count("<The fire spits.>"), 2)
