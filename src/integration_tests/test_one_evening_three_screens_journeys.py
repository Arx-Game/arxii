"""Journeys for an evening that one player spends on telnet and another in the browser.

Tamsin types on telnet, Orrin plays in the browser, and Isolde has a window of each open. They
stand in the Kettle, which opens onto the Garden. What one of them is told, the others are told
too, whichever way they play. Each test is something that differed when three people played it.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.test import tag
from evennia.objects.models import ObjectDB
from evennia.utils import create as evennia_create
from evennia.utils.idmapper.models import flush_cache

from integration_tests.harness import JourneyCase
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import ConditionCategoryFactory, ConditionTemplateFactory
from world.events.factories import EventFactory, EventHostFactory
from world.seeds.stealth_checks import seed_stealth_check_content
from world.stealth.services import CONCEALED_TEMPLATE_NAME, is_sneaking, start_sneaking
from world.traits.factories import CheckOutcomeFactory

#: Long enough that two separate draws of the words a room catches are never the same.
SECRET = " ".join(f"word{number}" for number in range(60))


@tag("regression")
class OneEveningThreeScreens(JourneyCase):
    """Regression for what a telnet player was not told, or was told differently."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_stealth_check_content()
        ConditionTemplateFactory(
            name=CONCEALED_TEMPLATE_NAME,
            category=ConditionCategoryFactory(
                name=CONCEALED_TEMPLATE_NAME, conceals_from_perception=True
            ),
        )
        kettle = cls.make_room("The Kettle")
        garden = cls.make_room("The Garden")
        evennia_create.create_object(
            "typeclasses.exits.Exit", key="garden", location=kettle, destination=garden
        )
        cls.people = [
            cls.make_player(name, room=kettle).pk
            for name in ("Tamsin Reed", "Orrin Vale", "Isolde Farrow")
        ]
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.tamsin, self.orrin, self.isolde = (ObjectDB.objects.get(pk=pk) for pk in self.people)
        self.watch(self.tamsin, self.orrin, self.isolde)

    def test_a_mutter_leaks_the_same_words_on_telnet_and_in_the_browser(self) -> None:
        """Regression for a mutter that leaked one set of words on telnet and another on the web."""
        self.telnet(self.tamsin, f"mutter Orrin={SECRET}")
        (row,) = self.mailbox(self.isolde).rows
        self.assertNotEqual(row, SECRET)
        self.assertIn(f'Tamsin Reed mutters, "{row}"', self.said(self.isolde))

    def test_help_for_a_command_wins_over_a_category_of_that_name(self) -> None:
        """Regression for ``help combat``, which listed two other commands and never combat."""
        # Evennia pages help to a session, and a journey character has none.
        screen = MagicMock(protocol_key="telnet")
        screen.protocol_flags = {"SCREENWIDTH": {0: 78}, "SCREENHEIGHT": {0: 200}}
        sessions = patch.object(self.tamsin.sessions, "get", return_value=[screen])
        sessions.start()
        self.addCleanup(sessions.stop)
        for topic, usage in (("combat", "combat flee"), ("directions", "directions stop")):
            with self.subTest(topic=topic):
                told = self.telnet(self.tamsin, f"help {topic}")
                self.assertIn(usage, told)
        # A category that no command is named after still lists what is in it.
        self.assertIn("breakfree", self.telnet(self.tamsin, "help conditions"))

    def test_a_hider_who_is_seen_on_arrival_is_told(self) -> None:
        """Regression for a hider who walked in, was seen by all, and was told nothing."""
        self.assertTrue(start_sneaking(self.isolde))
        with force_check_outcome(CheckOutcomeFactory(name="Seen", success_level=-1)):
            told = self.telnet(self.isolde, "garden")
        self.assertFalse(is_sneaking(self.isolde))
        self.assertIn("You are no longer hidden. People here can see you.", told)

    def test_telnet_is_told_when_a_scene_begins_and_ends(self) -> None:
        """Regression for a scene that began and ended with no word to a telnet player."""
        self.connect_telnet(self.tamsin)
        self.connect_telnet(self.isolde)
        begins, ended = "A scene begins here: The Late Hour.", "The scene here has ended."
        with self.captureOnCommitCallbacks(execute=True):
            answer = self.telnet(self.isolde, "scene start The Late Hour")
        self.assertTold(self.tamsin, begins)
        self.assertIn("A scene begins.", answer)
        self.assertNotIn(begins, answer)
        self.assertNotTold(self.orrin, begins)
        with self.captureOnCommitCallbacks(execute=True):
            answer = self.telnet(self.isolde, "scene finish")
        self.assertTold(self.tamsin, ended)
        self.assertIn("The scene comes to a close.", answer)
        self.assertNotIn(ended, answer)
        self.assertNotTold(self.orrin, ended)

    def test_telnet_is_told_when_an_event_begins_a_scene(self) -> None:
        """Regression for a telnet guest who read that a scene ended, and never that it began."""
        event = EventFactory(name="The Lamp Feast", location=self.tamsin.location.room_profile)
        EventHostFactory(event=event, persona=self.isolde.sheet_data.primary_persona)
        self.connect_telnet(self.tamsin)
        with self.captureOnCommitCallbacks(execute=True):
            answer = self.api_as(self.isolde).post(f"/api/events/{event.pk}/start/")
        self.assertEqual(answer.status_code, 200, answer.content)
        self.assertTold(self.tamsin, "A scene begins here: The Lamp Feast.")
        self.assertNotTold(self.orrin, "A scene begins here")
