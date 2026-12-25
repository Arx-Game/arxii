"""Journeys for a group roleplaying in one room for an evening.

Four people stand in the Gilded Heron while a scene runs, two of them at the corner table. Each
has a first name and a surname, as every character made in creation has. What is asked every
time is what a player's own screen shows: each line once, in order, and only what was accepted.
"""

from __future__ import annotations

from uuid import uuid4

from django.test import tag
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from commands.scene import CmdScene
from core.wire_options import TextFrameOption
from integration_tests.harness import JourneyCase
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import PlaceFactory, SceneFactory, SceneParticipationFactory
from world.scenes.models import Interaction
from world.scenes.place_models import PlacePresence
from world.scenes.services import active_persona_for_sheet

ADA, BRAM, CLEO, DOV = "Ada Marsh", "Bram Holloway", "Cleo Tarn", "Dov Pell"
MARK = "This happened to you."
NOT_AVAILABLE = "The selected target is unavailable for this interaction."


@tag("regression")
class AnEveningTogether(JourneyCase):
    """Regression for faults four players met in one evening at the Gilded Heron."""

    people: dict[str, int]
    table_pk: int
    scene_pk: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        heron = cls.make_room("The Gilded Heron")
        people = {name: cls.make_player(name, room=heron) for name in (ADA, BRAM, CLEO, DOV)}
        scene = SceneFactory(name="An evening", room=heron, privacy_mode=ScenePrivacyMode.PUBLIC)
        table = PlaceFactory(name="Corner Table", room=heron.room_profile)
        for character in people.values():
            SceneParticipationFactory(scene=scene, account=character.db_account)
        for name in (ADA, BRAM):
            PlacePresence.objects.create(
                place=table, persona=active_persona_for_sheet(people[name].sheet_data)
            )
        cls.table_pk = table.pk
        cls.scene_pk = scene.pk
        cls.people = {name: character.pk for name, character in people.items()}
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.ada, self.bram, self.cleo, self.dov = (
            ObjectDB.objects.get(pk=self.people[name]) for name in (ADA, BRAM, CLEO, DOV)
        )
        for character in (self.ada, self.bram, self.cleo, self.dov):
            self.telnet(character, "pose arrives.")
        self.watch(self.ada, self.bram, self.cleo, self.dov)

    def persona_pk(self, character: ObjectDB) -> int:
        return active_persona_for_sheet(character.sheet_data).pk

    def plain_lines(self, character: ObjectDB, needle: str) -> int:
        """How often the web page draws ``needle`` as a line of text: it drops an echo, because
        the row it echoes is already on the page."""
        drawn = 0
        for (text, *_args), _kwargs in self.mailbox(character).calls:
            words, options = text if isinstance(text, tuple) else (text, {})
            if words and needle in str(words):
                drawn += not options.get(TextFrameOption.INTERACTION_ECHO.value)
        return drawn

    def assert_shown_once(self, character: ObjectDB, needle: str) -> None:
        """``needle`` is on ``character``'s page once: as a row, or as a line of text."""
        rows = sum(needle in row for row in self.mailbox(character).rows)
        self.assertEqual(rows + self.plain_lines(character, needle), 1, character.key)

    def test_table_talk_is_on_every_page_once(self) -> None:
        """Regression for table talk shown twice to the people at the table."""
        self.telnet(self.ada, "tt deals the first hand.")
        self.web(
            self.ada,
            "pose",
            text="turns a card.",
            place=self.table_pk,
            client_request_id=str(uuid4()),
        )
        self.web(self.ada, "emit", text="A coin rolls off.", place=self.table_pk)
        for words in ("deals the first hand.", "turns a card.", "A coin rolls off."):
            for character in (self.ada, self.bram, self.cleo, self.dov):
                with self.subTest(words=words, who=character.key):
                    self.assert_shown_once(character, words)
                    self.assertEqual(self.said(character).count(words), 1)

    def test_a_refused_whisper_or_mutter_is_heard_by_nobody(self) -> None:
        """Regression for private words that reached a player who had blocked or muted the
        sender: the sender was told of a refusal after the words had gone out."""
        self.telnet(self.cleo, f"block {DOV}=enough of him")
        self.telnet(self.bram, f"mute {DOV}")
        for listener, name in ((self.cleo, CLEO), (self.bram, BRAM)):
            for verb in ("whisper", "mutter"):
                with self.subTest(verb=verb, name=name):
                    words = f"{verb} for {name}, the vault under the third stone"
                    told = self.telnet(self.dov, f"{verb} {name}={words}")
                    self.assertIn(NOT_AVAILABLE, told)
                    self.assertNotIn(words, told)
                    self.assertNotTold(listener, words)
                    self.assertFalse(Interaction.objects.filter(content=words).exists())

    def test_the_mark_follows_the_line_it_is_about(self) -> None:
        """Regression for "This happened to you." printed above the line of a web player."""
        self.connect_telnet(self.dov)
        before = len(self.mailbox(self.dov).lines)
        target = {"target_names": [DOV], "client_request_id": str(uuid4())}
        self.api_as(self.ada).post(
            "/api/interactions/submit-pose/",
            {
                "content": "nods to him.",
                "scene_id": self.scene_pk,
                "persona_id": self.persona_pk(self.ada),
                **target,
            },
            format="json",
        )
        self.web(self.ada, "say", text="Evening.", **{**target, "client_request_id": str(uuid4())})
        self.web(
            self.ada,
            "whisper",
            text="Not here.",
            target_persona_id=self.persona_pk(self.dov),
            client_request_id=str(uuid4()),
        )
        heard = [line for line in self.mailbox(self.dov).lines[before:] if line.strip()]
        self.assertEqual(
            heard,
            [
                f"{ADA} nods to him.",
                MARK,
                f'{ADA} says "Evening."',
                MARK,
                f'{ADA} whispers, "Not here."',
                MARK,
            ],
        )

    def test_a_first_name_addresses_the_one_person_who_has_it(self) -> None:
        """Regression for ``@Bram`` that reached nobody, and on telnet lost the word too."""
        for line, targets in (
            ("@Bram raises a cup.", [BRAM]),
            ("@holloway, @Cleo raise a cup.", [BRAM, CLEO]),
        ):
            with self.subTest(line=line):
                self.telnet(self.dov, f"pose {line}")
                row = Interaction.objects.order_by("pk").last()
                self.assertCountEqual([each.name for each in row.target_personas.all()], targets)
        sent = self.web(self.dov, "say", text="@Bram Well.", target_names=["Bram"]).detail
        self.assertTrue(sent.success, sent.message)
        row = Interaction.objects.order_by("pk").last()
        self.assertEqual([each.name for each in row.target_personas.all()], [BRAM])

    def test_a_name_two_people_share_addresses_neither(self) -> None:
        """Regression guard: a first name never picks one of two people."""
        self.make_player("Bram Tarn", room=self.dov.location)
        self.telnet(self.dov, "say @Bram Which of you.")
        row = Interaction.objects.order_by("pk").last()
        self.assertEqual(list(row.target_personas.all()), [])

    def test_help_shows_every_choice(self) -> None:
        """Regression for a choice that the help page read as colour markup."""
        shown = strip_ansi(CmdScene().get_help(self.dov, None))
        self.assertIn("[open|pose_order|strict]", shown)
