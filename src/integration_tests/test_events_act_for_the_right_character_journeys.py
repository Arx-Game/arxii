"""Journeys: events act for the right character, and invitations stay true (#5795).

One player has two characters, Anna and Bea. Bea also goes about as the Grey Lady. Hana
hosts as Mistress Quill. Gil is a guest, and Cass has blocked Hana. Each test is one row
of the issue, taken through the page's own requests or the typed command. The expected
behavior comes from the issue.
"""

from __future__ import annotations

from datetime import timedelta

from django.test import tag
from django.utils import timezone
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import CharacterFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.events.constants import EventStatus, InvitationResponse
from world.events.factories import EventFactory, EventHostFactory, EventInvitationFactory
from world.events.models import Event, EventHost, EventInvitation
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.scenes.factories import PersonaFactory
from world.scenes.models import Block, Mute, Persona, Scene, SceneParticipation

EVENTS = "/api/events/"
INVITATIONS = "/api/events/invitations/"
ROOM_BUSY = "A scene is already active here. The event can start once it ends."
PRIVATE_IN_PUBLIC = "A private event cannot be held in a publicly-listed room."


class EventsOfTwoCharacters(JourneyCase):
    """The one scenario: the hall, the players, their faces and a block."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        hall = cls.make_room("The Moon Hall")
        garden = cls.make_room("The Far Garden")
        anna = cls.make_player("Anna", room=hall)
        bea = CharacterFactory(db_key="Bea", location=hall)
        CharacterSheetFactory(character=bea)
        entry = RosterEntryFactory(character_sheet__character=bea)
        RosterTenureFactory(
            roster_entry=entry,
            player_data=anna.db_account.player_data,
            player_number=2,
            end_date=None,
        )
        bea.db_account = anna.db_account
        bea.save()
        hana = cls.make_player("Hana", room=garden)
        gil = cls.make_player("Gil", room=hall)
        cass = cls.make_player("Cass", room=hall)
        lady = PersonaFactory(character_sheet=bea.sheet_data, name="The Grey Lady")
        quill = PersonaFactory(character_sheet=hana.sheet_data, name="Mistress Quill")
        Block.objects.create(
            owner=cass.db_account.player_data,
            blocked_player=hana.db_account.player_data,
            account_level=True,
        )
        cls.pks = {
            "hall": hall.pk,
            "garden": garden.pk,
            "anna": anna.pk,
            "bea": bea.pk,
            "hana": hana.pk,
            "gil": gil.pk,
            "cass": cass.pk,
            "lady": lady.pk,
            "quill": quill.pk,
        }
        flush_cache()

    def who(self, name: str):
        from evennia.objects.models import ObjectDB

        return ObjectDB.objects.get(pk=self.pks[name])

    def face(self, name: str) -> Persona:
        return Persona.objects.get(pk=self.pks[name])

    def first_face(self, name: str) -> Persona:
        return self.who(name).sheet_data.primary_persona

    def wear(self, name: str, face: str) -> None:
        sheet = self.who(name).sheet_data
        sheet.active_persona = self.face(face)
        sheet.save(update_fields=["active_persona"])

    def event(self, host: Persona, *, room: str = "hall", **fields: object) -> Event:
        fields.setdefault("status", EventStatus.SCHEDULED)
        event = EventFactory(location=self.who(room).room_profile, **fields)
        EventHostFactory(event=event, persona=host, is_primary=True)
        return event

    def create_body(self, room: str = "hall", **fields: object) -> dict:
        return {
            "name": "A Supper",
            "location": self.who(room).room_profile.pk,
            "is_public": True,
            "scheduled_real_time": (timezone.now() + timedelta(days=3)).isoformat(),
        } | fields

    def invite(self, host: str, event: Event, target: Persona, **fields: object):
        body = {"event": event.pk, "target_type": "persona", "target_id": target.pk} | fields
        return self.api_as(self.who(host)).post(INVITATIONS, body, format="json")


class TheTabDecidesWhoActs(EventsOfTwoCharacters):
    @tag("regression")
    def test_the_tab_that_plays_bea_hosts_and_annas_invitation_is_still_annas(self) -> None:
        """Regression for #5795. The first character of the account hosted and answered."""
        bea_tab = self.api_as(self.who("bea"))

        made = bea_tab.post(EVENTS, self.create_body(), format="json")

        self.assertEqual(made.status_code, 201, made.content)
        detail = bea_tab.get(f"{EVENTS}{Event.objects.get(name='A Supper').pk}/").json()
        self.assertEqual([host["persona_name"] for host in detail["hosts"]], ["Bea"])
        event = self.event(self.face("quill"), name="Quill's Ball")
        invitation = EventInvitationFactory(event=event, target_persona=self.first_face("anna"))
        answered = bea_tab.post(
            f"{INVITATIONS}{invitation.pk}/respond/", {"response": "accept"}, format="json"
        )
        self.assertEqual(answered.status_code, 200, answered.content)

    @tag("regression")
    def test_an_invitation_to_her_first_face_is_answered_while_she_wears_another(self) -> None:
        """Regression for #5795. The answer was compared with the face worn at the moment."""
        event = self.event(self.face("quill"))
        invitation = EventInvitationFactory(event=event, target_persona=self.first_face("bea"))
        self.wear("bea", "lady")

        answered = self.api_as(self.who("bea")).post(
            f"{INVITATIONS}{invitation.pk}/respond/", {"response": "accept"}, format="json"
        )

        self.assertEqual(answered.status_code, 200, answered.content)
        told = self.telnet(self.who("bea"), f"event rsvp {invitation.pk} answer=decline")
        self.assertIn("You decline the invitation", told)
        invitation = EventInvitation.objects.get(pk=invitation.pk)
        self.assertEqual(invitation.response, InvitationResponse.DECLINED)


class AnyFaceKeepsItsEvent(EventsOfTwoCharacters):
    @tag("regression")
    def test_a_host_and_a_guest_under_other_faces_keep_their_pages(self) -> None:
        """Regression for #5795. Only the first face counted, for hosts and for guests."""
        self.wear("hana", "quill")
        hana = self.api_as(self.who("hana"))
        made = hana.post(EVENTS, self.create_body(name="Quill's Salon"), format="json")
        self.assertEqual(made.status_code, 201, made.content)
        salon = Event.objects.get(name="Quill's Salon")

        page = hana.get(f"{EVENTS}{salon.pk}/").json()

        self.assertTrue(page["is_host"])
        scheduled = hana.post(f"{EVENTS}{salon.pk}/schedule/")
        self.assertEqual(scheduled.status_code, 200, scheduled.content)
        # A guest reads the face, and nothing that names who wears it.
        guest = self.api_as(self.who("gil")).get(f"{EVENTS}{salon.pk}/")
        self.assertEqual(guest.json()["hosts"][0]["persona_name"], "Mistress Quill")
        self.assertNotIn("Hana", guest.content.decode())
        # A private event, with an invitation sent to the Grey Lady.
        private = self.event(self.face("quill"), is_public=False, name="The Closed Door")
        EventInvitationFactory(event=private, target_persona=self.face("lady"))
        seen = self.api_as(self.who("anna")).get(f"{EVENTS}{private.pk}/")
        self.assertEqual(seen.status_code, 200, seen.content)


class AStartedEventHasAnOwner(EventsOfTwoCharacters):
    @tag("regression")
    def test_the_people_there_own_its_scene_and_a_host_elsewhere_ends_it(self) -> None:
        """Regression for #5795. Nobody owned the scene, and a second began over a first."""
        event = self.event(self.first_face("hana"))
        hana = self.api_as(self.who("hana"))

        started = hana.post(f"{EVENTS}{event.pk}/start/")

        self.assertEqual(started.status_code, 200, started.content)
        scene = Scene.objects.get(event=event)
        # A row says that its player shared the scene, which pays XP and kudos. Hana is not there.
        rows = SceneParticipation.objects.filter(scene=scene).values_list("account_id", "is_owner")
        present = {(self.who(name).db_account.pk, True) for name in ("anna", "gil", "cass")}
        self.assertEqual(set(rows), present)
        second = self.event(self.first_face("hana"), name="On Top")
        over = hana.post(f"{EVENTS}{second.pk}/start/")
        self.assertEqual(over.status_code, 400, over.content)
        self.assertEqual(over.json()["detail"], ROOM_BUSY)
        ended = hana.post(f"{EVENTS}{event.pk}/complete/")
        self.assertEqual(ended.status_code, 200, ended.content)
        scene.refresh_from_db()
        self.assertFalse(scene.is_active)


class TheHallsInvitations(EventsOfTwoCharacters):
    @tag("regression")
    def test_only_an_invitation_that_can_be_answered_is_listed(self) -> None:
        """Regression for #5795. A cancelled or finished event kept its row in the Hall."""
        target = self.first_face("bea")
        rows = {}
        for status in (
            EventStatus.DRAFT,
            EventStatus.SCHEDULED,
            EventStatus.ACTIVE,
            EventStatus.COMPLETED,
            EventStatus.CANCELLED,
        ):
            event = self.event(self.face("quill"), status=status, name=f"{status} supper")
            rows[status] = EventInvitationFactory(event=event, target_persona=target).pk

        listed = self.api_as(self.who("anna")).get(f"{INVITATIONS}?answerable=true").json()

        self.assertEqual(
            {row["id"] for row in listed["results"]},
            {rows[EventStatus.DRAFT], rows[EventStatus.SCHEDULED]},
        )

    @tag("regression")
    def test_a_row_names_the_event_its_time_and_who_asked(self) -> None:
        """Regression for #5795. The row showed the invitee's own name and nothing else."""
        self.wear("hana", "quill")
        event = self.event(self.face("quill"), name="Quill's Ball")
        self.assertEqual(self.invite("hana", event, self.face("lady")).status_code, 201)

        listed = self.api_as(self.who("bea")).get(f"{INVITATIONS}?answerable=true").json()

        row = listed["results"][0]
        self.assertEqual(row["event"], event.pk)
        self.assertEqual(row["event_name"], "Quill's Ball")
        self.assertEqual(row["invited_by_name"], "Mistress Quill")
        self.assertIn("event_scheduled_real_time", row)
        self.assertEqual(row["viewer_character_id"], self.who("bea").pk)
        # Only the invitee is told who asked: a guest must not tie a mask to the hosting face.
        host = EventHost.objects.get(event=event)
        host.persona = self.first_face("hana")
        host.save(update_fields=["persona"])
        guest = self.api_as(self.who("gil")).get(f"{EVENTS}{event.pk}/").json()
        self.assertEqual([entry["invited_by_name"] for entry in guest["invitations"]], [None])

    @tag("regression")
    def test_a_blocked_players_invitation_and_notice_do_not_arrive(self) -> None:
        """Regression for #5795. The invitation recorded no sender, so a block missed it."""
        event = self.event(self.first_face("hana"), is_public=False, name="Hana's Night")
        cass = self.who("cass")
        self.watch(cass)

        sent = self.invite("hana", event, self.first_face("cass"))

        # The host is told what she is told for any guest.
        self.assertEqual(sent.status_code, 201, sent.content)
        self.assertNotTold(cass, "Hana's Night")
        listed = self.api_as(cass).get(f"{INVITATIONS}?answerable=true").json()
        self.assertEqual(listed["results"], [])
        self.assertEqual(self.api_as(cass).get(f"{EVENTS}{event.pk}/").status_code, 404)
        self.assertNotIn("Hana's Night", strip_ansi(self.telnet(cass, "event")))

    @tag("regression")
    def test_a_muted_players_invitation_and_notice_do_not_arrive(self) -> None:
        """Regression for #5795. The invitation recorded no sender, so a mute missed it too.

        The mute is of the whole player. A mute of one face hides what that face says in a scene.
        """
        event = self.event(self.first_face("hana"), name="Hana's Night")
        gil = self.who("gil")
        Mute.objects.create(
            owner=self.account_of(gil).player_data,
            muted_persona=self.first_face("hana"),
            muted_player=self.account_of(self.who("hana")).player_data,
            account_level=True,
        )
        self.watch(gil)

        sent = self.invite("hana", event, self.first_face("gil"))

        self.assertEqual(sent.status_code, 201, sent.content)
        self.assertNotTold(gil, "Hana's Night")
        listed = self.api_as(gil).get(f"{INVITATIONS}?answerable=true").json()
        self.assertEqual(listed["results"], [])

    @tag("regression")
    def test_an_invitation_is_sent_only_in_a_face_of_the_senders_own(self) -> None:
        """Regression for #5795. The sender on record is the one a block is read against."""
        event = self.event(self.first_face("hana"))

        sent = self.invite(
            "hana",
            event,
            self.first_face("gil"),
            invited_by_persona=self.first_face("anna").pk,
        )

        self.assertEqual(sent.status_code, 400, sent.content)
        unknown = self.invite("hana", event, self.first_face("gil"), invited_by_persona=999999)
        self.assertEqual(unknown.status_code, 400, unknown.content)
        self.assertFalse(EventInvitation.objects.exists())

    @tag("regression")
    def test_a_co_hosts_invitation_is_on_record_as_their_own(self) -> None:
        """Regression for #5795. The sender on record decides whose block hides it."""
        event = self.event(self.first_face("gil"))
        EventHostFactory(event=event, persona=self.first_face("hana"), is_primary=False)
        cass = self.who("cass")
        self.watch(cass)

        sent = self.invite("hana", event, self.first_face("cass"))

        self.assertEqual(sent.status_code, 201, sent.content)
        self.assertNotTold(cass, "invites you")

    @tag("regression")
    def test_a_staff_players_hall_leaves_out_a_blocked_sender(self) -> None:
        """Regression for #5795. Staff read every row, the Hall's included."""
        account = self.who("cass").db_account
        account.is_staff = True
        account.save(update_fields=["is_staff"])
        event = self.event(self.first_face("hana"))
        self.assertEqual(self.invite("hana", event, self.first_face("cass")).status_code, 201)

        listed = self.api_as(self.who("cass")).get(f"{INVITATIONS}?answerable=true").json()

        self.assertEqual(listed["results"], [])


class TheRefusalSaysWhy(EventsOfTwoCharacters):
    @tag("regression")
    def test_the_create_form_s_own_request_makes_an_event(self) -> None:
        """Regression for #5795. The form sends no in-game date and the API demanded one.
        The page then opens the event by the number in the answer, which had none."""
        made = self.api_as(self.who("anna")).post(EVENTS, self.create_body(), format="json")

        self.assertEqual(made.status_code, 201, made.content)
        self.assertEqual(made.json().get("id"), Event.objects.get(name="A Supper").pk)

    @tag("regression")
    def test_a_private_event_in_a_public_room_is_refused_in_a_sentence(self) -> None:
        """Regression for #5795. The reason was filed under a field name the page dropped."""
        refused = self.api_as(self.who("anna")).post(
            EVENTS, self.create_body(is_public=False), format="json"
        )

        self.assertEqual(refused.status_code, 400)
        self.assertEqual(refused.json(), {"non_field_errors": [PRIVATE_IN_PUBLIC]})


class TheTypedList(EventsOfTwoCharacters):
    @tag("regression")
    def test_event_lists_what_is_coming_soonest_first_and_my_own_drafts(self) -> None:
        """Regression for #5795. Finished events came first, and strangers' drafts showed."""
        now = timezone.now()
        quill = self.face("quill")
        for name, status, days, host in (
            ("Old Feast", EventStatus.COMPLETED, -9, quill),
            ("Late Dance", EventStatus.SCHEDULED, 8, quill),
            ("Tonight", EventStatus.ACTIVE, 0, quill),
            ("Soon Supper", EventStatus.SCHEDULED, 2, quill),
            ("Secret Plan", EventStatus.DRAFT, 3, quill),
            ("My Own Plan", EventStatus.DRAFT, 4, self.face("lady")),
        ):
            self.event(host, name=name, status=status, scheduled_real_time=now + timedelta(days))

        told = strip_ansi(self.telnet(self.who("bea"), "event"))

        rows = [line for line in told.splitlines() if line.startswith("[#")]
        listed = [row.split("] ", 1)[1].split(" (")[0] for row in rows]
        self.assertEqual(listed, ["Tonight", "Soon Supper", "My Own Plan", "Late Dance"])
