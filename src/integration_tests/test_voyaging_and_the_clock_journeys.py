"""Voyages, ``who``, ``where`` and ``time`` typed as a player types them (#5350).

Each line goes through the real command handler and its form, and the replies are the shared
refusal lines the spec names.
"""

from __future__ import annotations

from django.test import tag

from integration_tests.harness import JourneyCase
from world.narrative.models import UserCategoryMute
from world.ships.factories import ShipDetailsFactory
from world.travel.constants import VoyageStatus
from world.travel.factories import TravelHubFactory, TravelMethodFactory
from world.travel.models import Voyage, VoyageInvite


class SettingOutOnAVoyage(JourneyCase):
    """Ysmay leads a party from the harbor; Hobb answers her invitation."""

    def setUp(self) -> None:
        super().setUp()
        self.harbor = TravelHubFactory(name="Harbor")
        self.bridge = TravelHubFactory(name="Stonebridge")
        self.walking = TravelMethodFactory(name="Walking", is_default=True)
        TravelMethodFactory(name="Riding")
        room = self.harbor.room_profile.objectdb
        self.ysmay = self.make_player("Ysmay", room=room)
        self.hobb = self.make_player("Hobb", room=room)

    def test_a_voyage_is_started_by_the_name_of_a_hub(self) -> None:
        told = self.telnet(self.ysmay, "voyage Stonebridge")
        self.assertIn("You set out for Stonebridge.", told)
        told = self.telnet(self.ysmay, "voyage status")
        self.assertIn("DRAFT voyage to Stonebridge via Walking.", told)

    def test_a_hub_nobody_has_is_not_found(self) -> None:
        self.assertIn("'Atlantis' not found.", self.telnet(self.ysmay, "voyage Atlantis"))

    def test_the_travel_method_is_chosen_by_name(self) -> None:
        told = self.telnet(self.ysmay, "voyage method Riding")
        self.assertIn("Travel method set to Riding.", told)
        self.assertIn("'Skiff' not found.", self.telnet(self.ysmay, "voyage method Skiff"))

    def test_an_invitation_is_answered_by_its_number(self) -> None:
        self.telnet(self.ysmay, "voyage Stonebridge")
        told = self.telnet(self.ysmay, "voyage invite Hobb")
        self.assertIn("You invite Hobb to join your voyage.", told)
        invite = VoyageInvite.objects.get()
        told = self.telnet(self.hobb, "voyage status")
        self.assertIn(f"#{invite.pk}: Voyage to Stonebridge (invited by Ysmay)", told)

        self.assertIn("'999999' not found.", self.telnet(self.hobb, "voyage accept 999999"))
        told = self.telnet(self.hobb, "voyage accept " + str(invite.pk))
        self.assertIn("You accepted the voyage invitation.", told)

    def test_the_web_sends_the_same_party_by_number(self) -> None:
        started = self.web(
            self.ysmay,
            "start_voyage",
            destination_id=self.bridge.pk,
            travel_method_id=self.walking.pk,
        )
        self.assertTrue(started.detail.success, started.detail.message)
        invited = self.web(
            self.ysmay,
            "invite_to_voyage",
            target_persona_id=self.hobb.sheet_data.primary_persona.pk,
        )
        self.assertTrue(invited.detail.success, invited.detail.message)
        invite = VoyageInvite.objects.get()
        answered = self.web(self.hobb, "respond_voyage_invite", invite_id=invite.pk, accept=True)
        self.assertEqual(answered.detail.message, "You accepted the voyage invitation.")
        refused = self.web(self.hobb, "respond_voyage_invite", invite_id=999999, accept=True)
        self.assertFalse(refused.detail.success)

    @tag("regression")
    def test_a_ship_is_sailed_only_by_those_who_own_it(self) -> None:
        """Regression for #5034. The ship a voyage named was never checked, so a player could
        sail a stranger's ship and use up its provisions."""
        ship = ShipDetailsFactory(
            building__owner_persona=self.hobb.sheet_data.primary_persona,
        )
        sent = {
            "destination_id": self.bridge.pk,
            "travel_method_id": self.walking.pk,
            "ship_id": ship.pk,
        }

        refused = self.web(self.ysmay, "start_voyage", **sent)
        self.assertFalse(refused.detail.success, refused.detail.message)
        self.assertEqual(refused.detail.message, "You are not able to do that.")
        self.assertFalse(Voyage.objects.exists())

        # The owner sails it.
        started = self.web(self.hobb, "start_voyage", **sent)
        self.assertTrue(started.detail.success, started.detail.message)
        self.assertEqual(Voyage.objects.get().ship_id, ship.pk)

    def test_a_declined_invitation_is_declined(self) -> None:
        self.telnet(self.ysmay, "voyage Stonebridge")
        self.telnet(self.ysmay, "voyage invite Hobb")
        invite = VoyageInvite.objects.get()
        told = self.telnet(self.hobb, f"voyage decline {invite.pk}")
        self.assertIn("You declined the voyage invitation.", told)
        invite.refresh_from_db()
        self.assertEqual(invite.response, VoyageInvite.Response.DECLINED)

    def test_the_party_leader_ends_the_voyage(self) -> None:
        self.telnet(self.ysmay, "voyage Stonebridge")
        self.assertIn("You end your journey here.", self.telnet(self.ysmay, "voyage stop"))
        told = self.telnet(self.ysmay, "voyage status")
        self.assertIn("You are not currently on a voyage.", told)
        self.assertEqual(Voyage.objects.get().status, VoyageStatus.ABANDONED)

    def test_nobody_on_no_voyage_is_told_so(self) -> None:
        told = self.telnet(self.hobb, "voyage depart")
        self.assertIn("That cannot be done now. You are not on a voyage.", told)

    def test_a_bare_voyage_shows_the_usage(self) -> None:
        self.assertIn("voyage <destination>", self.telnet(self.hobb, "voyage"))


class ReadingTheClockAndTheCrowd(JourneyCase):
    """``time`` and its weather echo, ``who`` and ``where``."""

    def setUp(self) -> None:
        super().setUp()
        self.ysmay = self.make_player("Ysmay", room=self.make_room("The Quay"))

    def test_time_reads_the_clock_and_the_weather_echo_is_squelched_and_restored(self) -> None:
        self.assertIn("Server time:", self.telnet(self.ysmay, "time"))
        for _ in range(2):  # asking twice is harmless, and one word lifts it
            self.assertIn("Weather echoes squelched.", self.telnet(self.ysmay, "weather squelch"))
        self.assertEqual(UserCategoryMute.objects.count(), 1)
        self.assertIn("weather echoes squelched", self.telnet(self.ysmay, "time"))
        self.assertIn("Weather echoes restored.", self.telnet(self.ysmay, "time unsquelch"))
        self.assertNotIn("weather echoes squelched", self.telnet(self.ysmay, "time"))

    def test_who_and_where_answer(self) -> None:
        self.assertTrue(self.telnet(self.ysmay, "who"))
        self.assertTrue(self.telnet(self.ysmay, "where"))

    def test_a_word_they_do_not_read_shows_the_usage(self) -> None:
        self.assertIn("time squelch", self.telnet(self.ysmay, "time later"))
