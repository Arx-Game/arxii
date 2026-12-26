"""Journeys: the calendar, the web page and the table of an event (#2357, #2869, #3093).

Ysmay hosts at the Feast Hall. The hall takes one event at a time, each event goes through
its stages in order, the web page runs the same evening as the typed lines, and what she
spends and sets out makes her house look grander. The evening itself, from invitation to
the last guest leaving, is ``HostingAGathering`` in
``test_gatherings_coffers_and_wares_journeys.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from integration_tests.harness import JourneyCase
from world.currency.services import get_or_create_purse, transfer
from world.events.constants import EventStatus, InvitationResponse
from world.events.models import Event, EventInvitation
from world.events.services import (
    add_host,
    create_event,
    designate_catering_container,
    set_room_description_overlay,
)
from world.events.types import EventError
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.models import ItemInstance
from world.roster.factories import FamilyFactory
from world.scenes.constants import ScenePrivacyMode
from world.scenes.models import Scene, SceneParticipation
from world.societies.factories import (
    OrganizationFactory,
    OrganizationMembershipFactory,
    SocietyFactory,
)
from world.societies.houses.models import HouseStature

HALL_TAKEN = "Another event is scheduled within 6 hours at this location."
NO_SCHEDULE = "This event cannot be scheduled from its current status."
NO_START = "This event cannot be started from its current status."
CATER_SHUT = "Food can only be set out at a scheduled or active event."
NO_COMPLETE = "This event cannot be completed from its current status."


class AnEveningAtTheHall(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        hall = cls.make_room("The Feast Hall")
        ysmay, hobb = (cls.make_player(name, room=hall) for name in ("Ysmay", "Hobb"))
        cls.hosted_at = timezone.now() + timedelta(days=7)
        gala = create_event(
            name="The Grand Gala",
            location_id=hall.room_profile.pk,
            scheduled_real_time=cls.hosted_at,
            scheduled_ic_time=datetime(1012, 1, 14, 20, 0, tzinfo=UTC),
            host_persona=cls.persona(ysmay),
        )
        cls.hall_id, cls.ysmay_id, cls.hobb_id = hall.pk, ysmay.pk, hobb.pk
        cls.gala_id = gala.pk
        cls.build_more(ysmay)
        flush_cache()

    @classmethod
    def build_more(cls, ysmay) -> None:
        """What a subclass adds to the world before the identity map is emptied."""

    def setUp(self) -> None:
        super().setUp()
        self.hall, self.ysmay, self.hobb = (
            ObjectDB.objects.get(pk=pk) for pk in (self.hall_id, self.ysmay_id, self.hobb_id)
        )
        self.gala = Event.objects.get(pk=self.gala_id)
        self.watch(self.hobb)

    @staticmethod
    def persona(character):
        return character.sheet_data.primary_persona

    def run_event(self, *steps: str, event: Event | None = None) -> str:
        """Type each step as the host; returns the last reply."""
        pk = (event or self.gala).pk
        return [self.telnet(self.ysmay, f"event {step} {pk}") for step in steps][-1]

    def host_at(self, name: str, hours_after_the_gala: int) -> str:
        when = timezone.localtime(self.hosted_at + timedelta(hours=hours_after_the_gala))
        return self.telnet(
            self.ysmay,
            f"event create name={name} room=The Feast Hall when={when:%Y-%m-%d %H:%M}",
        )


class KeepingTheHallsCalendar(AnEveningAtTheHall):
    def test_the_hall_takes_one_event_at_a_time(self) -> None:
        self.assertIn(HALL_TAKEN, self.host_at("Too Soon", 2))
        self.assertIn(HALL_TAKEN, self.host_at("Too Late to Tidy", -5))
        self.assertIn("You create the event 'Next Morning'", self.host_at("Next Morning", 12))
        self.assertFalse(Event.objects.filter(name__startswith="Too").exists())

        # An event does not stand in its own way when it is moved.
        page = self.api(self.account_of(self.ysmay))
        an_hour_on = (self.hosted_at + timedelta(hours=1)).isoformat()
        moved = page.patch(
            f"/api/events/{self.gala.pk}/", {"scheduled_real_time": an_hour_on}, format="json"
        )
        self.assertEqual(moved.status_code, 200, moved.content)
        into_the_next = (self.hosted_at + timedelta(hours=10)).isoformat()
        refused = page.patch(
            f"/api/events/{self.gala.pk}/", {"scheduled_real_time": into_the_next}, format="json"
        )
        self.assertEqual(refused.status_code, 400)
        self.assertIn(HALL_TAKEN, str(refused.json()))

    def test_a_cancelled_or_finished_event_frees_the_hall(self) -> None:
        self.run_event("schedule", "start", "complete")
        self.assertIn("You create the event 'Second Supper'", self.host_at("Second Supper", 1))
        self.run_event("cancel", event=Event.objects.get(name="Second Supper"))
        self.assertIn("You create the event 'Third Supper'", self.host_at("Third Supper", 1))

    def test_each_stage_follows_the_one_before(self) -> None:
        self.assertIn(NO_START, self.run_event("start"))
        self.assertIn(NO_COMPLETE, self.run_event("complete"))
        self.assertIn(NO_SCHEDULE, self.run_event("schedule", "schedule"))
        self.assertIn(NO_COMPLETE, self.run_event("complete"))
        self.assertIn("has started", self.run_event("start"))
        self.assertIn(NO_START, self.run_event("start"))
        self.assertIn(NO_SCHEDULE, self.run_event("schedule"))
        self.assertIn(
            "Cannot cancel an active event. Use complete to end it.", self.run_event("cancel")
        )
        self.assertEqual(Scene.objects.filter(event=self.gala).count(), 1)
        self.assertIn("is complete", self.run_event("complete"))
        self.assertIn(
            "Cannot cancel a completed or already-cancelled event.", self.run_event("cancel")
        )

        self.host_at("Autumn Tea", 24)
        tea = Event.objects.get(name="Autumn Tea")
        self.assertIn("has been cancelled", self.run_event("schedule", "cancel", event=tea))

    def test_a_public_evening_opens_a_public_scene_at_the_hall(self) -> None:
        self.run_event("schedule", "start")
        scene = Scene.objects.get(event=self.gala)
        self.assertEqual(scene.name, "The Grand Gala")
        self.assertEqual(scene.room, self.hall)
        self.assertEqual(scene.privacy_mode, ScenePrivacyMode.PUBLIC)
        self.run_event("complete")
        scene.refresh_from_db()
        self.assertFalse(scene.is_active)
        self.assertIsNotNone(scene.date_finished)

    def test_the_hall_is_dressed_for_the_evening_and_undressed_after(self) -> None:
        set_room_description_overlay(self.gala, "Paper lanterns.")
        set_room_description_overlay(self.gala, "Silver banners hang from every beam.")
        self.assertNotIn("Silver banners", self.telnet(self.hobb, "look"))
        self.run_event("schedule", "start")
        looked = self.telnet(self.hobb, "look")
        self.assertIn("Silver banners hang from every beam.", looked)
        self.assertNotIn("Paper lanterns.", looked)
        self.run_event("complete")
        self.assertNotIn("Silver banners", self.telnet(self.hobb, "look"))

    def test_a_second_host_runs_it_too_and_a_society_is_invited(self) -> None:
        add_host(self.gala, self.persona(self.hobb))
        self.assertIn(
            "'The Grand Gala' is now scheduled.",
            self.telnet(self.hobb, f"event schedule {self.gala.pk}"),
        )
        peerage = SocietyFactory(name="The Peerage")
        told = self.telnet(self.hobb, f"event invite {self.gala.pk} society={peerage.pk}")
        self.assertIn("You invite The Peerage to 'The Grand Gala'.", told)
        shown = self.telnet(self.hobb, f"event show {self.gala.pk}")
        self.assertIn("The Peerage", shown)
        self.assertIn("Ysmay (primary)", shown)
        self.assertNotIn("Hobb (primary)", shown)


class RunningItFromTheWebPage(AnEveningAtTheHall):
    def setUp(self) -> None:
        super().setUp()
        self.url = f"/api/events/{self.gala.pk}/"
        self.host = self.api(self.account_of(self.ysmay))
        self.guest = self.api(self.account_of(self.hobb))

    def step(self, page, name: str) -> tuple[int, str]:
        response = page.post(f"{self.url}{name}/")
        self.gala.refresh_from_db()
        return response.status_code, self.gala.status

    def test_the_buttons_run_the_evening_for_those_who_may(self) -> None:
        self.assertEqual(self.step(self.guest, "schedule"), (403, EventStatus.DRAFT))
        self.assertEqual(self.step(self.host, "start"), (400, EventStatus.DRAFT))
        staff = self.api(AccountFactory(is_staff=True))
        self.assertEqual(self.step(staff, "schedule"), (200, EventStatus.SCHEDULED))
        before = timezone.now()
        self.assertEqual(self.step(self.host, "start"), (200, EventStatus.ACTIVE))
        self.assertTrue(before <= self.gala.started_at <= timezone.now())
        self.assertIsNone(self.gala.ended_at)
        self.assertEqual(self.step(self.host, "complete"), (200, EventStatus.COMPLETED))
        self.assertTrue(self.gala.started_at <= self.gala.ended_at <= timezone.now())

    def test_the_scenes_gm_may_end_the_evening_and_not_call_it_off(self) -> None:
        self.run_event("schedule", "start")
        self.assertFalse(self.guest.get(self.url).json()["is_gm"])
        scene = Scene.objects.get(event=self.gala)
        SceneParticipation.objects.update_or_create(
            scene=scene, account=self.account_of(self.hobb), defaults={"is_gm": True}
        )
        self.assertTrue(self.guest.get(self.url).json()["is_gm"])
        self.assertEqual(self.step(self.guest, "cancel"), (403, EventStatus.ACTIVE))
        self.assertEqual(self.step(self.guest, "complete"), (200, EventStatus.COMPLETED))

    def test_the_host_calls_it_off(self) -> None:
        self.assertEqual(self.step(self.host, "cancel"), (200, EventStatus.CANCELLED))
        listed = self.guest.get("/api/events/").json()["results"]
        self.assertEqual(listed, [])

    def test_the_calendar_is_read_searched_and_filtered(self) -> None:
        self.run_event("schedule")
        self.host_at("Quiet Reading", 24)
        for page in (self.guest, self.api()):
            rows = page.get("/api/events/").json()["results"]
            self.assertEqual([row["name"] for row in rows], ["The Grand Gala", "Quiet Reading"])
            self.assertEqual(rows[0]["scheduled_ic_display"], "Dreaming 14 (1/14/1012)")
        for query, names in (
            ({"search": "Gala"}, ["The Grand Gala"]),
            ({"status": "draft"}, ["Quiet Reading"]),
        ):
            rows = self.guest.get("/api/events/", query).json()["results"]
            self.assertEqual([row["name"] for row in rows], names)
        detail = self.guest.get(self.url).json()
        self.assertEqual(detail["name"], "The Grand Gala")
        self.assertEqual(detail["scheduled_ic_display"], "Dreaming 14 (1/14/1012)")
        self.assertEqual(self.api().post("/api/events/", {"name": "Mine"}).status_code, 403)

    GUESTS_URL = "/api/events/invitations/"

    def invite(self, page, character, **fields: object):
        body = {
            "event": self.gala.pk,
            "target_type": "persona",
            "target_id": self.persona(character).pk,
        }
        return page.post(self.GUESTS_URL, body | fields, format="json")

    def hobbs_invitation(self) -> tuple[EventInvitation, str]:
        """Hobb is invited: the invitation and its address."""
        self.assertEqual(self.invite(self.host, self.hobb).status_code, 201)
        invitation = EventInvitation.objects.get(event=self.gala)
        return invitation, f"{self.GUESTS_URL}{invitation.pk}/"

    def test_the_host_alone_invites_and_each_guest_once(self) -> None:
        self.assertEqual(self.invite(self.guest, self.hobb).status_code, 403)
        sent = self.invite(self.host, self.hobb, invited_by_persona=self.persona(self.ysmay).pk)
        self.assertEqual(sent.status_code, 201, sent.content)
        self.assertEqual(sent.json()["target_name"], "Hobb")
        invitation = EventInvitation.objects.get(event=self.gala)
        self.assertEqual(invitation.invited_by, self.persona(self.ysmay))
        self.assertEqual(self.invite(self.host, self.hobb).status_code, 409)
        nobody = self.invite(self.host, self.hobb, target_id=999999)
        self.assertEqual(nobody.status_code, 404)

    def test_the_guest_alone_answers(self) -> None:
        invitation, row = self.hobbs_invitation()
        for page, answer, code, stands in (
            (self.guest, "maybe", 400, InvitationResponse.PENDING),
            (self.host, "accept", 400, InvitationResponse.PENDING),
            (self.guest, "accept", 200, InvitationResponse.ACCEPTED),
            (self.guest, "decline", 200, InvitationResponse.DECLINED),
        ):
            answered = page.post(f"{row}respond/", {"response": answer}, format="json")
            self.assertEqual(answered.status_code, code, answered.content)
            invitation.refresh_from_db()
            self.assertEqual(invitation.response, stands)

    def test_the_host_alone_strikes_a_guest_and_nobody_once_it_has_begun(self) -> None:
        _, row = self.hobbs_invitation()
        self.assertEqual(self.guest.delete(row).status_code, 403)
        self.assertEqual(self.host.delete(row).status_code, 204)
        self.assertFalse(EventInvitation.objects.exists())

        _, row = self.hobbs_invitation()
        self.run_event("schedule", "start")
        self.assertEqual(self.host.delete(row).status_code, 400)
        self.assertEqual(self.invite(self.host, self.ysmay).status_code, 400)


class SpendingOnTheEvening(AnEveningAtTheHall):
    """What Ysmay spends and sets out shows on House Lavish, whose standing is 10,000."""

    @classmethod
    def build_more(cls, ysmay) -> None:
        house = OrganizationFactory(name="House Lavish", family=FamilyFactory(name="Lavish"))
        OrganizationMembershipFactory(organization=house, persona=cls.persona(ysmay), rank=1)
        HouseStature.objects.create(organization=house, true_total=10_000, perceived_total=10_000)

    def setUp(self) -> None:
        super().setUp()
        self.stature = HouseStature.objects.get(organization__name="House Lavish")

    def thing(self, name: str, *, container: bool = False, edible: bool = False) -> ItemInstance:
        return ItemInstanceFactory(
            template=ItemTemplateFactory(
                name=name,
                is_container=container,
                is_consumable=edible,
                max_charges=1 if edible else 0,
            ),
            game_object=ObjectDBFactory(db_key=name, location=self.ysmay),
            holder_character_sheet=self.ysmay.sheet_data,
        )

    def standing(self) -> int:
        self.stature.refresh_from_db()
        return self.stature.perceived_total

    def coins(self) -> int:
        purse = get_or_create_purse(self.ysmay.sheet_data)
        purse.refresh_from_db()
        return purse.balance

    def spend(self, amount: int) -> str:
        return self.telnet(
            self.ysmay, f"event grandeur {self.gala.pk} category=venue amount={amount}"
        )

    def test_coin_makes_the_house_look_grander(self) -> None:
        transfer(
            amount=200_000,
            reason="journey seed",
            to_purse=get_or_create_purse(self.ysmay.sheet_data),
        )
        shut = "Grandeur can only be invested at a scheduled or active event."
        self.assertIn(shut, self.spend(100_000))
        self.run_event("schedule", "start")
        self.assertIn("You invest in the venue", self.spend(100_000))
        self.run_event("complete")
        # 100,000 coppers are 100 points, and their square root is a score of 10.
        # Each point of score lifts the standing by 150.
        self.assertEqual(self.standing(), 11_500)
        self.assertIn(shut, self.spend(1_000))
        self.assertEqual(self.coins(), 100_000)

    def test_a_little_coin_changes_nothing_and_calling_it_off_returns_none(self) -> None:
        transfer(
            amount=45_000,
            reason="journey seed",
            to_purse=get_or_create_purse(self.ysmay.sheet_data),
        )
        self.run_event("schedule", "start")
        self.spend(4_000)
        self.run_event("complete")
        self.assertEqual(self.standing(), 10_000)

        self.host_at("Winter Ball", 24)
        ball = Event.objects.get(name="Winter Ball")
        self.run_event("schedule", event=ball)
        # 40,000 is a score of 6, which would show on the house if the ball were held.
        self.telnet(self.ysmay, f"event grandeur {ball.pk} category=decor amount=40000")
        self.assertEqual(self.coins(), 1_000)
        self.run_event("cancel", event=ball)
        self.assertEqual(self.coins(), 1_000)
        self.assertEqual(ball.grandeur_contributions.get().amount_spent, 40_000)
        self.assertEqual(self.standing(), 10_000)

    def test_a_vessel_set_out_remembers_each_evening(self) -> None:
        self.thing("Amphora", container=True)
        self.thing("Pewter Spoon")
        self.assertIn("There is no event here.", self.telnet(self.ysmay, "event cater Amphora"))
        self.run_event("schedule", "start")
        self.assertIn(
            "'Pewter Spoon' not found.", self.telnet(self.ysmay, "event cater Pewter Spoon")
        )
        for _ in range(2):
            told = self.telnet(self.ysmay, "event cater Amphora")
            self.assertIn("Amphora is set out for The Grand Gala.", told)
        souvenir = "This Amphora was used for catering at The Grand Gala."
        looked = strip_ansi(self.telnet(self.ysmay, "look Amphora"))
        self.assertEqual(looked.count(souvenir), 1)
        self.assertNotIn("catering", self.telnet(self.ysmay, "look Pewter Spoon"))
        self.run_event("complete")
        self.assertIn("There is no event here.", self.telnet(self.ysmay, "event cater Amphora"))

        # The vessel serves again and remembers both evenings.
        self.host_at("Harvest Ball", 24)
        self.run_event("schedule", event=Event.objects.get(name="Harvest Ball"))
        self.telnet(self.ysmay, "event cater Amphora")
        looked = strip_ansi(self.telnet(self.ysmay, "look Amphora"))
        self.assertIn(souvenir, looked)
        self.assertIn("This Amphora was used for catering at Harvest Ball.", looked)

    def test_only_a_vessel_is_set_out_and_only_while_the_event_is_on(self) -> None:
        """The rule itself; on the line, the search for a vessel or an event refuses first."""
        amphora, spoon = self.thing("Amphora", container=True), self.thing("Pewter Spoon")
        self.gala.status = EventStatus.ACTIVE
        with self.assertRaises(EventError) as refused:
            designate_catering_container(self.gala, self.ysmay, spoon)
        self.assertEqual(
            refused.exception.user_message, "Only a container can be flagged for catering."
        )
        for status in (EventStatus.DRAFT, EventStatus.COMPLETED, EventStatus.CANCELLED):
            self.gala.status = status
            with self.assertRaises(EventError) as refused:
                designate_catering_container(self.gala, self.ysmay, amphora)
            self.assertEqual(refused.exception.user_message, CATER_SHUT, status)
        self.assertFalse(self.gala.catering.exists())

    def test_the_dishes_set_out_feed_the_standing(self) -> None:
        amphora = self.thing("Amphora", container=True)
        self.thing("Pewter Spoon")
        self.run_event("schedule", "start")
        self.telnet(self.ysmay, "event cater Amphora")
        dishes = [self.thing(f"Dish {n}", edible=True) for n in range(6)]
        self.telnet(self.ysmay, "put Pewter Spoon in Amphora")
        for dish in dishes:
            told = self.telnet(self.ysmay, f"put {dish.template.name} in Amphora")
            self.assertIn("into Amphora", told)
        # Taking a dish back out does not undo having set it out, and putting it in again
        # does not count it twice.
        self.telnet(self.ysmay, "get Dish 0 from Amphora")
        self.telnet(self.ysmay, "put Dish 0 in Amphora")
        self.telnet(self.ysmay, "get Dish 1 from Amphora")
        self.run_event("complete")
        self.assertEqual(self.standing(), 10_900)  # six dishes, 150 each
        self.assertTrue(ItemInstance.objects.filter(pk=amphora.pk).exists())
