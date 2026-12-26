"""Who may hold an event in a room that is not publicly listed (#5034)."""

from datetime import timedelta

from django.test import tag
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory, RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.events.constants import EventStatus
from world.events.factories import EventFactory, EventHostFactory
from world.events.models import Event
from world.gm.factories import GMProfileFactory, StoryAreaFactory
from world.locations.factories import LocationOwnershipFactory, LocationTenancyFactory
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import SceneFactory
from world.scenes.interaction_services import get_active_scene
from world.scenes.models import Scene
from world.stories.factories import SessionRequestFactory
from world.stories.models import SessionRequest
from world.stories.tests.played_by import play_as


class EventRoomRightsTests(APITestCase):
    """A room that is not publicly listed hosts events only by someone with a right to it."""

    def setUp(self) -> None:
        self.room = RoomProfileFactory(is_public=False)
        self.account = AccountFactory()
        self.sheet = self.played_sheet(self.account)
        self.client.force_authenticate(user=self.account)

    def played_sheet(self, account) -> CharacterSheet:
        sheet = CharacterSheetFactory()
        play_as(account, sheet, select=True)
        return sheet

    def make_owner(self, sheet: CharacterSheet) -> None:
        LocationOwnershipFactory(
            on_room=True, room_profile=self.room, holder_persona=sheet.primary_persona
        )

    def create(self, room=None):
        when = (timezone.now() + timedelta(days=2)).isoformat()
        return self.client.post(
            "/api/events/",
            {
                "name": "The Open House",
                "location": (room or self.room).pk,
                "is_public": True,
                "scheduled_real_time": when,
                "scheduled_ic_time": when,
            },
            format="json",
        )

    def assert_created(self, response) -> None:
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)

    def scheduled_event(self, sheet: CharacterSheet, room=None) -> Event:
        event = EventFactory(location=room or self.room, status=EventStatus.SCHEDULED)
        EventHostFactory(event=event, persona=sheet.primary_persona)
        return event

    def start(self, event: Event):
        return self.client.post(f"/api/events/{event.pk}/start/")

    def schedule_session(self, session: SessionRequest, host: CharacterSheet, room, *, days: int):
        return self.client.post(
            reverse("sessionrequest-create-event", kwargs={"pk": session.pk}),
            {
                "name": "Session One",
                "scheduled_real_time": (timezone.now() + timedelta(days=days)).isoformat(),
                "host_persona": host.primary_persona.pk,
                "location_id": room.pk,
            },
            format="json",
        )

    @tag("regression")
    def test_a_stranger_cannot_create_an_event_in_a_private_room(self) -> None:
        """Regression for #5034. Any room's number was accepted as an event's location."""
        response = self.create()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertFalse(Event.objects.filter(location=self.room).exists())

    @tag("regression")
    def test_a_guest_key_is_not_enough(self) -> None:
        """Regression for #5034. A guest may enter a room and may not open it to everyone."""
        LocationTenancyFactory(
            room_profile=self.room, tenant_persona=self.sheet.primary_persona, as_guest=True
        )
        response = self.create()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)

    @tag("regression")
    def test_a_stranger_cannot_start_a_public_event_over_a_private_scene(self) -> None:
        """Regression for #5034. The event's public scene took the room's lines from then on."""
        private = SceneFactory(location=self.room, privacy_mode=ScenePrivacyMode.PRIVATE)
        response = self.start(self.scheduled_event(self.sheet))
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertEqual(get_active_scene(self.room.objectdb), private)

    @tag("regression")
    def test_a_host_who_lost_the_room_cannot_start_there(self) -> None:
        """Regression for #5034. The right is asked for again when the event starts."""
        response = self.start(self.scheduled_event(self.sheet))
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertFalse(Scene.objects.filter(location=self.room).exists())

    @tag("regression")
    def test_the_owner_cannot_start_an_event_over_a_running_scene(self) -> None:
        """Regression for #5034. The people in the running scene did not agree to the event."""
        self.make_owner(self.sheet)
        private = SceneFactory(location=self.room, privacy_mode=ScenePrivacyMode.PRIVATE)
        event = self.scheduled_event(self.sheet)
        response = self.start(event)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertEqual(get_active_scene(self.room.objectdb), private)
        private.finish_scene()
        self.assertEqual(self.start(event).status_code, status.HTTP_200_OK)

    @tag("regression")
    def test_a_gm_cannot_schedule_a_session_in_a_strangers_room(self) -> None:
        """Regression for #5034. A session request turned any room's number into an event."""
        gm = GMProfileFactory()
        gm_sheet = self.played_sheet(gm.account)
        session = SessionRequestFactory()
        session.episode.chapter.story.owners.add(gm.account)
        self.client.force_authenticate(user=gm.account)
        response = self.schedule_session(session, gm_sheet, self.room, days=2)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertIn("location_id", response.data)
        self.assertIsNone(SessionRequest.objects.get(pk=session.pk).event_id)

    @tag("regression")
    def test_a_gm_cannot_borrow_the_room_of_a_host_they_do_not_play(self) -> None:
        """Regression for #5034. The form counted the tenancy of any host the GM named."""
        self.make_owner(self.sheet)
        gm = GMProfileFactory()
        self.played_sheet(gm.account)
        session = SessionRequestFactory()
        session.episode.chapter.story.owners.add(gm.account)
        self.client.force_authenticate(user=gm.account)
        borrowed = self.schedule_session(session, self.sheet, self.room, days=2)
        self.assertEqual(borrowed.status_code, status.HTTP_400_BAD_REQUEST, borrowed.data)
        self.assertIn("location_id", borrowed.data)
        self.assertFalse(Event.objects.filter(location=self.room).exists())

    def test_a_gm_schedules_a_session_in_their_own_character_s_room(self) -> None:
        gm = GMProfileFactory()
        gm_sheet = self.played_sheet(gm.account)
        self.make_owner(gm_sheet)
        session = SessionRequestFactory()
        session.episode.chapter.story.owners.add(gm.account)
        self.client.force_authenticate(user=gm.account)
        self.assert_created(self.schedule_session(session, gm_sheet, self.room, days=2))

    def test_a_gm_schedules_a_session_in_a_public_room_when_it_is_free(self) -> None:
        gm = GMProfileFactory()
        gm_sheet = self.played_sheet(gm.account)
        tavern = RoomProfileFactory(is_public=True)
        first, second = SessionRequestFactory(), SessionRequestFactory()
        for session in (first, second):
            session.episode.chapter.story.owners.add(gm.account)
        self.client.force_authenticate(user=gm.account)
        self.assert_created(self.schedule_session(first, gm_sheet, tavern, days=2))
        taken = self.schedule_session(second, gm_sheet, tavern, days=2)
        self.assertEqual(taken.status_code, status.HTTP_400_BAD_REQUEST, taken.data)
        self.assertIn("scheduled_real_time", taken.data)
        self.assert_created(self.schedule_session(second, gm_sheet, tavern, days=5))

    def test_the_owner_and_a_tenant_hold_events_there(self) -> None:
        self.make_owner(self.sheet)
        self.assert_created(self.create())
        tenant_room = RoomProfileFactory(is_public=False)
        LocationTenancyFactory(room_profile=tenant_room, tenant_persona=self.sheet.primary_persona)
        self.assert_created(self.create(tenant_room))
        response = self.start(self.scheduled_event(self.sheet, tenant_room))
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

    def test_anyone_holds_an_event_in_a_public_room_once_it_is_free(self) -> None:
        tavern = RoomProfileFactory(is_public=True)
        self.assert_created(self.create(tavern))
        running = SceneFactory(location=tavern, privacy_mode=ScenePrivacyMode.PUBLIC)
        event = self.scheduled_event(self.sheet, tavern)
        self.assertEqual(self.start(event).status_code, status.HTTP_400_BAD_REQUEST)
        running.finish_scene()
        response = self.start(event)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

    def test_staff_create_and_start_events_anywhere(self) -> None:
        staff = AccountFactory(is_staff=True)
        self.played_sheet(staff)
        self.client.force_authenticate(user=staff)
        self.assert_created(self.create())
        response = self.start(self.scheduled_event(self.sheet))
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

    def test_a_gm_holds_events_in_their_own_story_area(self) -> None:
        gm = GMProfileFactory()
        gm_sheet = self.played_sheet(gm.account)
        room = RoomProfileFactory(is_public=False, area=StoryAreaFactory(gm=gm).area)
        self.client.force_authenticate(user=gm.account)
        self.assert_created(self.create(room))
        response = self.start(self.scheduled_event(gm_sheet, room))
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

    @tag("regression")
    def test_a_host_starts_a_session_in_the_room_of_the_gm_who_scheduled_it(self) -> None:
        """Regression for #5034. Only staff could start it: the host has no right to the GM's
        room, and the GM is not the host."""
        gm = GMProfileFactory()
        self.played_sheet(gm.account)
        area = StoryAreaFactory(gm=gm)
        room = RoomProfileFactory(is_public=False, area=area.area)
        session = SessionRequestFactory()
        session.episode.chapter.story.owners.add(gm.account)
        self.client.force_authenticate(user=gm.account)
        self.assert_created(self.schedule_session(session, self.sheet, room, days=2))
        session.refresh_from_db()

        self.client.force_authenticate(user=self.account)
        scheduled = self.client.post(f"/api/events/{session.event_id}/schedule/")
        self.assertEqual(scheduled.status_code, status.HTTP_200_OK, scheduled.data)
        # The GM's right is asked for when the event starts, as a host's is.
        other = GMProfileFactory()
        area.gm = other
        area.save()
        refused = self.start(session.event)
        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST, refused.data)
        area.gm = gm
        area.save()
        started = self.start(session.event)
        self.assertEqual(started.status_code, status.HTTP_200_OK, started.data)
