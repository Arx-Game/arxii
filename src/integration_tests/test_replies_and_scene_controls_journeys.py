"""Journeys for answering a line and for running a scene from the web (#5778).

One evening, built once: Ysmay, Hobb and Bram stand in the Lantern while a scene runs. Ysmay
and Hobb sit at the Hearth and Bram does not. Corin was named the scene's GM and owns nothing,
Marrow is staff, and Odo only watches. Each test changes one piece of it.

Bram is the third person: whatever answers a whisper, a mutter or table talk, he is shown no
row of it, live or on a later read. A whisper reaches him on telnet as nothing at all.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from unittest.mock import PropertyMock, patch
from uuid import uuid4

from django.test import tag
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.types import ActionResult
from evennia_extensions.factories import ObjectDBFactory
from integration_tests.harness import JourneyCase
from world.companions.factories import CompanionFactory
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, GMTableFactory, GMTableMembershipFactory
from world.scenes.constants import (
    InteractionMode,
    PersonaType,
    ReactionWindowKind,
    ScenePrivacyMode,
)
from world.scenes.factories import (
    PersonaFactory,
    PlaceFactory,
    SceneFactory,
    SceneParticipationFactory,
)
from world.scenes.models import Interaction, InteractionThread, Scene
from world.scenes.narrator import narrate_room_outcome
from world.scenes.place_models import PlacePresence
from world.scenes.services import active_persona_for_sheet
from world.scenes.thread_services import thread_anchor_id
from world.vitals.constants import CharacterLifeState
from world.vitals.factories import CharacterVitalsFactory

SUBMIT_POSE = "/api/interactions/submit-pose/"
CANNOT_REPLY = "You cannot reply to that."
VOICE_SPENT = "The scene of your death has closed; your voice is spent."


class TheLanternEvening(JourneyCase):
    """The situation every journey in this module starts from."""

    room_pk: int
    scene_pk: int
    hearth_pk: int
    people: dict[str, int]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        lantern = cls.make_room("The Lantern")
        people = {
            name: cls.make_player(name, room=lantern)
            for name in ("Ysmay", "Hobb", "Bram", "Corin", "Marrow", "Odo")
        }
        scene = SceneFactory(
            name="The Lantern Hour", room=lantern, privacy_mode=ScenePrivacyMode.PUBLIC
        )
        for name, standing in (
            ("Ysmay", {"is_owner": True}),
            ("Hobb", {}),
            ("Bram", {}),
            ("Corin", {"is_gm": True}),
        ):
            SceneParticipationFactory(scene=scene, account=people[name].db_account, **standing)
        staff = people["Marrow"].db_account
        staff.is_staff = True
        staff.save(update_fields=["is_staff"])
        hearth = PlaceFactory(name="The Hearth", room=lantern.room_profile)
        for name in ("Ysmay", "Hobb"):
            PlacePresence.objects.create(
                place=hearth, persona=active_persona_for_sheet(people[name].sheet_data)
            )
        cls.room_pk = lantern.pk
        cls.scene_pk = scene.pk
        cls.hearth_pk = hearth.pk
        cls.people = {name: character.pk for name, character in people.items()}
        flush_cache()

    def person(self, name: str) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.people[name])

    def persona_pk(self, name: str) -> int:
        return active_persona_for_sheet(self.person(name).sheet_data).pk

    def room(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.room_pk)

    def scene(self) -> Scene:
        return Scene.objects.get(pk=self.scene_pk)

    def line(self, content: str) -> Interaction:
        """The stored line that reads *content*, as the reader's page got it."""
        return Interaction.objects.get(content=content)

    @staticmethod
    def answering(line: Interaction) -> dict[str, Any]:
        """The reference the web client sends with an answer to *line*."""
        return {"reply_to": {"id": line.pk, "timestamp": line.timestamp.isoformat()}}

    def send(self, name: str, key: str, text: str, **kwargs: Any) -> ActionResult:
        """*name* sends a line the way the web composer does, with an id of its own."""
        kwargs.setdefault("client_request_id", str(uuid4()))
        return self.web(self.person(name), key, text=text, **kwargs).detail

    def whisper(self, name: str, to: str, text: str, **kwargs: Any) -> ActionResult:
        return self.send(name, "whisper", text, target_persona_id=self.persona_pk(to), **kwargs)

    def mutter(self, name: str, to: str, text: str) -> None:
        """*name* mutters on telnet. The room's fragment is a random choice of words, so it is
        fixed here to one that holds none of them."""
        with patch("world.scenes.interaction_services.mutter_fragment", return_value="... ..."):
            self.telnet(self.person(name), f"mutter {to}={text}")

    def pose(self, name: str, content: str, **fields: Any):
        """*name* poses into the running scene from the web."""
        return self.api(self.account_of(self.person(name))).post(
            SUBMIT_POSE,
            {
                "client_request_id": str(uuid4()),
                "content": content,
                "scene_id": self.scene_pk,
                "persona_id": self.persona_pk(name),
                **fields,
            },
            format="json",
        )

    def feed_read_by(self, name: str) -> dict[str, dict[str, Any]]:
        """The scene's feed as *name*'s page loads it, by what each line says."""
        read = self.api(self.account_of(self.person(name))).get(
            "/api/interactions/", {"scene": self.scene_pk}
        )
        self.assertEqual(read.status_code, 200, read.content)
        return {row["content"]: row for row in read.json()["results"]}

    def assert_answers(self, answer: str, line: Interaction, *, read_by: str) -> None:
        """*answer* is stored as an answer to *line*, and *read_by*'s page says so."""
        stored = self.line(answer)
        self.assertIsNotNone(stored.thread_id, f"{answer!r} is not linked to anything")
        self.assertEqual(thread_anchor_id(stored.thread_id), line.pk)
        self.assertEqual(self.feed_read_by(read_by)[answer]["reply_to"]["id"], str(line.pk))

    def assert_no_row_for_bram(self, *lines: str) -> None:
        bram = self.person("Bram")
        feed = self.feed_read_by("Bram")
        for content in lines:
            self.assertNotShownRow(bram, content)
            self.assertNotIn(content, feed)


class AnsweringALine(TheLanternEvening):
    """Every way of speaking that the composer offers carries the line it answers."""

    def setUp(self) -> None:
        super().setUp()
        self.watch(*(self.person(name) for name in ("Ysmay", "Hobb", "Bram")))

    def test_a_whisper_back_answers_the_whisper_and_nobody_else_reads_it(self) -> None:
        """Whispers can be answered back and forth, and Bram, who stands
        in the same room, reads none of it on the web or on telnet."""
        bram = self.person("Bram")
        self.connect_telnet(bram)
        self.telnet(self.person("Ysmay"), "whisper Hobb=The key is under the stone.")
        first = self.line("The key is under the stone.")

        told = self.whisper("Hobb", "Ysmay", "Which stone.", **self.answering(first))
        self.assertTrue(told.success, told.message)
        self.assert_answers("Which stone.", first, read_by="Ysmay")
        second = self.line("Which stone.")
        told = self.whisper("Ysmay", "Hobb", "The third one.", **self.answering(second))
        self.assertTrue(told.success, told.message)
        self.assertTold(self.person("Hobb"), 'Ysmay whispers, "The third one."')

        said = ("The key is under the stone.", "Which stone.", "The third one.")
        self.assert_no_row_for_bram(*said)
        for content in said:
            self.assertNotTold(bram, content)

    @tag("regression")
    def test_table_talk_answers_table_talk(self) -> None:
        """Regression for #5778. Two people at one table are each other's audience, and the
        answer was refused because their two lists of receivers name each other. Bram, who is
        not at the table, is shown neither line."""
        self.send("Ysmay", "pose", "deals the cards.", place=self.hearth_pk)
        dealt = self.line("deals the cards.")

        told = self.send("Hobb", "pose", "folds.", place=self.hearth_pk, **self.answering(dealt))
        self.assertTrue(told.success, told.message)
        self.assert_answers("folds.", dealt, read_by="Ysmay")
        self.assertShownRow(self.person("Ysmay"), "folds.")
        self.assert_no_row_for_bram("deals the cards.", "folds.")

    @tag("regression")
    def test_table_talk_is_answered_after_somebody_leaves_the_table(self) -> None:
        """Regression for #5778. Fewer people hear the answer than heard the line, so it goes
        out. Once somebody new sits down, the answer would reach a person who could not read
        the line, and it is refused before anybody hears it."""
        corin = PlacePresence.objects.create(
            place_id=self.hearth_pk, persona_id=self.persona_pk("Corin")
        )
        self.send("Ysmay", "pose", "deals to three.", place=self.hearth_pk)
        dealt = self.line("deals to three.")
        corin.delete()
        told = self.send(
            "Hobb", "pose", "takes two cards.", place=self.hearth_pk, **self.answering(dealt)
        )
        self.assertTrue(told.success, told.message)
        self.assert_answers("takes two cards.", dealt, read_by="Ysmay")

        PlacePresence.objects.create(place_id=self.hearth_pk, persona_id=self.persona_pk("Bram"))
        told = self.send(
            "Hobb", "pose", "shows his hand.", place=self.hearth_pk, **self.answering(dealt)
        )
        self.assertFalse(told.success)
        self.assertEqual(told.message, CANNOT_REPLY)
        self.assertNotTold(self.person("Bram"), "shows his hand.")
        self.assertNotShownRow(self.person("Bram"), "shows his hand.")

    @tag("regression")
    def test_a_mutter_is_answered_with_a_whisper(self) -> None:
        """Regression for #5778. The full words of a mutter were for Hobb alone, so his answer
        is a whisper back, and a pose to the room does not count as an answer to them."""
        self.mutter("Ysmay", "Hobb", "The vault opens at midnight tonight.")
        muttered = self.line("The vault opens at midnight tonight.")
        told = self.whisper("Hobb", "Ysmay", "I will be there.", **self.answering(muttered))
        self.assertTrue(told.success, told.message)
        self.assert_answers("I will be there.", muttered, read_by="Ysmay")

        refused = self.pose("Hobb", "nods about midnight.", **self.answering(muttered))
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(refused.json()["detail"], CANNOT_REPLY)
        self.assert_no_row_for_bram("I will be there.", "nods about midnight.")
        self.assertNotTold(self.person("Bram"), "midnight tonight")

    @tag("regression")
    def test_a_mutter_answered_before_the_change_can_be_answered_again(self) -> None:
        """Regression for a mutter that had an answer before #5778. Its thread was held by the
        scene, so every later answer was refused. Hobb now whispers back twice, the poses that
        answered it then still answer it, and Bram reads neither the mutter nor the whispers."""
        self.mutter("Ysmay", "Hobb", "The ferry leaves without us.")
        muttered = self.line("The ferry leaves without us.")
        self.telnet(self.person("Hobb"), "pose shrugs at that.")
        self.telnet(self.person("Corin"), "pose looks at the river.")
        old_answers = ("shrugs at that.", "looks at the river.")
        old = InteractionThread.objects.create(
            holder_kind=InteractionThread.HolderKind.SCENE,
            holder_id=self.scene_pk,
            scene_id=self.scene_pk,
        )
        for row in (muttered, *(self.line(pose) for pose in old_answers)):
            row.thread = old
            row.save(update_fields=["thread"])

        for answer in ("Then we walk.", "All night, if we must."):
            told = self.whisper("Hobb", "Ysmay", answer, **self.answering(muttered))
            self.assertTrue(told.success, told.message)
        read = self.feed_read_by("Ysmay")
        for answer in ("Then we walk.", "All night, if we must.", *old_answers):
            self.assertEqual(read[answer]["reply_to"]["id"], str(muttered.pk), answer)
        read = self.feed_read_by("Bram")
        for pose in old_answers:
            self.assertIsNone(read[pose]["reply_to"], pose)
        self.assert_no_row_for_bram(
            "The ferry leaves without us.", "Then we walk.", "All night, if we must."
        )

    @tag("regression")
    def test_a_mutter_to_two_is_answered_to_the_one_who_spoke(self) -> None:
        """Regression for #5778. Hobb and Corin both heard Ysmay; Hobb whispers back to her
        alone, which is fewer people than heard the mutter, and she can answer him in turn."""
        self.mutter("Ysmay", "Hobb,Corin", "The gate is unwatched after dusk.")
        muttered = self.line("The gate is unwatched after dusk.")
        told = self.whisper("Hobb", "Ysmay", "Until when.", **self.answering(muttered))
        self.assertTrue(told.success, told.message)
        self.assert_answers("Until when.", muttered, read_by="Ysmay")

        until = self.line("Until when.")
        told = self.whisper("Ysmay", "Hobb", "The first bell.", **self.answering(until))
        self.assertTrue(told.success, told.message)
        self.assert_answers("The first bell.", until, read_by="Hobb")
        wider = self.whisper("Ysmay", "Bram", "The gate, tonight.", **self.answering(until))
        self.assertFalse(wider.success)
        self.assertNotTold(self.person("Bram"), "The gate, tonight.")

    @tag("regression")
    def test_a_table_answer_to_the_room_is_answered_at_the_table(self) -> None:
        """Regression for #5778. Hobb answers Bram's pose at the table, and Ysmay answers Hobb
        there. Hobb's line sits in a thread of the room's, and hers was refused."""
        self.telnet(self.person("Bram"), "pose drops his cup.")
        self.send(
            "Hobb",
            "pose",
            "laughs under his breath.",
            place=self.hearth_pk,
            **self.answering(self.line("drops his cup.")),
        )
        laughed = self.line("laughs under his breath.")
        told = self.send(
            "Ysmay", "pose", "hides a smile.", place=self.hearth_pk, **self.answering(laughed)
        )
        self.assertTrue(told.success, told.message)
        self.assert_answers("hides a smile.", laughed, read_by="Hobb")
        self.assert_no_row_for_bram("laughs under his breath.", "hides a smile.")

    @tag("regression")
    def test_a_gms_private_words_are_answered_in_private(self) -> None:
        """Regression for #5778. Corin's ``pemit`` was for Hobb alone. A pose to the room was
        stored as an answer to it; a whisper back is one."""
        GMProfileFactory(account=self.person("Corin").db_account, level=GMLevel.STARTING)
        self.telnet(self.person("Corin"), "pemit Hobb=The wine tastes of almonds.")
        told_hobb = self.line("The wine tastes of almonds.")
        refused = self.pose("Hobb", "stares at the wine.", **self.answering(told_hobb))
        self.assertEqual(refused.status_code, 400, refused.content)
        told = self.whisper("Hobb", "Corin", "Who poured it.", **self.answering(told_hobb))
        self.assertTrue(told.success, told.message)
        self.assert_answers("Who poured it.", told_hobb, read_by="Corin")
        self.assert_no_row_for_bram("The wine tastes of almonds.", "Who poured it.")

    @tag("regression")
    def test_a_refused_answer_is_heard_by_nobody(self) -> None:
        """Regression for a GM's private emit and a companion's pose that were heard first and
        refused as answers afterwards. Corin's private words cannot answer a pose the room
        heard, and the pose of Hobb's hound cannot answer a whisper."""
        hobb = self.person("Hobb")
        GMProfileFactory(account=self.person("Corin").db_account, level=GMLevel.STARTING)
        hound = CompanionFactory(
            owner=hobb.sheet_data,
            name="Bracken",
            objectdb=ObjectDBFactory(db_key="Bracken", location=self.room()),
        )
        self.telnet(self.person("Ysmay"), "pose drops a bone.")
        self.telnet(self.person("Ysmay"), "whisper Hobb=Call him off.")
        self.watch(hobb)

        refusals = {
            "The bone is poisoned.": self.web(
                self.person("Corin"),
                "pemit",
                text="The bone is poisoned.",
                receivers=["Hobb"],
                **self.answering(self.line("drops a bone.")),
            ),
            "Bracken growls.": self.web(
                hobb,
                "companion_emote",
                text="Bracken growls.",
                companion_id=hound.pk,
                **self.answering(self.line("Call him off.")),
            ),
        }
        for words, told in refusals.items():
            with self.subTest(words=words):
                self.assertEqual(told.detail.message, CANNOT_REPLY)
                for name in ("Hobb", "Bram", "Corin"):
                    self.assertNotTold(self.person(name), words)
                self.assertFalse(Interaction.objects.filter(content=words).exists())

    @tag("regression")
    def test_no_way_of_speaking_to_the_room_answers_private_words(self) -> None:
        """Regression for #5778. Whatever way of speaking an answer to a whisper or to table
        talk is sent by, one that the room would hear is refused before the room hears it."""
        bram = self.person("Bram")
        self.telnet(self.person("Ysmay"), "whisper Hobb=Only you know this.")
        self.send("Ysmay", "pose", "slides a coin across.", place=self.hearth_pk)
        for private in ("Only you know this.", "slides a coin across."):
            line = self.line(private)
            for key in ("pose", "say", "emit"):
                with self.subTest(private=private, key=key):
                    words = f"answers {private} by {key}"
                    told = self.send("Hobb", key, words, **self.answering(line))
                    self.assertFalse(told.success)
                    self.assertEqual(told.message, CANNOT_REPLY)
                    self.assertNotTold(bram, words)
                    self.assertNotShownRow(bram, words)
                    self.assertFalse(Interaction.objects.filter(content=words).exists())
            with self.subTest(private=private, key="submit-pose"):
                words = f"answers {private} from the scene"
                self.assertEqual(self.pose("Hobb", words, **self.answering(line)).status_code, 400)
                self.assertNotTold(bram, words)
                self.assertNotShownRow(bram, words)

    def test_an_answer_to_a_line_of_a_fight_goes_to_the_room(self) -> None:
        """Hobb answers what the game wrote; everybody reads his words,
        and they are stored as an answer to that line."""
        blow = narrate_room_outcome(self.room(), "Hobb's shield splits under the blow.")
        self.assertEqual(blow.mode, InteractionMode.OUTCOME)
        posed = self.pose("Hobb", "throws the halves aside.", **self.answering(blow))
        self.assertEqual(posed.status_code, 201, posed.content)
        self.assert_answers("throws the halves aside.", blow, read_by="Bram")
        self.assertShownRow(self.person("Bram"), "throws the halves aside.")
        self.assertTold(self.person("Bram"), "Hobb throws the halves aside.")

    @tag("regression")
    def test_a_say_and_an_emit_answer_a_pose_and_are_sent_once(self) -> None:
        """Regression for #5778. Each carries the line it answers. The composer sends an
        unanswered line again under the same id, and the room hears it once."""
        self.telnet(self.person("Ysmay"), "pose opens the shutters.")
        opened = self.line("opens the shutters.")
        for key, words, heard in (
            ("say", "Who goes there", 'Hobb says "Who goes there"'),
            ("emit", "A cold wind blows in.", "A cold wind blows in."),
        ):
            with self.subTest(key=key):
                request = {"client_request_id": str(uuid4()), **self.answering(opened)}
                for _attempt in range(2):
                    told = self.send("Hobb", key, words, **request)
                    self.assertTrue(told.success, told.message)
                self.assert_answers(words, opened, read_by="Bram")
                lines = self.mailbox(self.person("Bram")).lines
                self.assertEqual(sum(heard in line for line in lines), 1, lines)

    @tag("regression")
    def test_an_emit_answer_still_marks_who_it_names(self) -> None:
        """Regression for #5778. An emit sent with a reply names people as a pose does."""
        self.telnet(self.person("Ysmay"), "pose opens the shutters.")
        told = self.send(
            "Hobb",
            "emit",
            "A cold wind finds Ysmay.",
            target_names=["Ysmay"],
            **self.answering(self.line("opens the shutters.")),
        )
        self.assertTrue(told.success, told.message)
        named = self.line("A cold wind finds Ysmay.").target_personas.values_list("pk", flat=True)
        self.assertEqual(list(named), [self.persona_pk("Ysmay")])

    @tag("regression")
    def test_an_emit_that_names_somebody_else_is_not_the_same_emit(self) -> None:
        """Regression for #5778. The same words under the same id, but to another person or at
        a table, were taken for a repeat of the first line. A pose was already refused there."""
        self.telnet(self.person("Ysmay"), "pose opens the shutters.")
        request = {
            "client_request_id": str(uuid4()),
            **self.answering(self.line("opens the shutters.")),
        }
        words = "A cold wind finds you."
        self.assertTrue(self.send("Hobb", "emit", words, target_names=["Ysmay"], **request).success)
        for changed in (
            {"target_names": ["Bram"]},
            {"target_names": ["Ysmay"], "place": self.hearth_pk},
        ):
            with self.subTest(changed=changed):
                again = self.send("Hobb", "emit", words, **changed, **request)
                self.assertFalse(again.success)
                self.assertEqual(again.message, "This request was already used for different text.")

    @tag("regression")
    def test_only_who_heard_a_private_emit_may_react_to_it(self) -> None:
        """Regression for #5778. Bram heard nothing of Corin's ``pemit``. The people it was
        sent to and the people who may react to it are the same."""
        GMProfileFactory(account=self.person("Corin").db_account, level=GMLevel.STARTING)
        self.telnet(self.person("Corin"), "pemit Hobb=The wine tastes of almonds.")
        row = self.line("The wine tastes of almonds.")
        for name, answer in (("Bram", 400), ("Hobb", 201)):
            with self.subTest(name=name):
                reacted = self.api(self.account_of(self.person(name))).post(
                    "/api/reaction-windows/react-to-interaction/",
                    {
                        "interaction_id": row.pk,
                        "persona_id": self.persona_pk(name),
                        "kind": ReactionWindowKind.KUDOS,
                        "choice": "kudos",
                    },
                    format="json",
                )
                self.assertEqual(reacted.status_code, answer, reacted.content)

    @tag("regression")
    def test_a_companions_pose_answers_a_line(self) -> None:
        """Regression for #5778. The banner shows while Hobb speaks as his hound, too."""
        hobb = self.person("Hobb")
        hound = CompanionFactory(
            owner=hobb.sheet_data,
            name="Bracken",
            objectdb=ObjectDBFactory(db_key="Bracken", location=self.room()),
        )
        self.telnet(self.person("Ysmay"), "pose drops a bone.")
        dropped = self.line("drops a bone.")
        client = self.api(self.account_of(hobb))
        url = f"/api/companions/companions/{hound.pk}/emote/"

        def emote(text: str, line: Interaction):
            return client.post(
                url,
                {"text": text, "client_request_id": str(uuid4()), **self.answering(line)},
                format="json",
                headers={"X-Character-ID": str(hobb.pk)},
            )

        posed = emote("Bracken takes the bone.", dropped)
        self.assertEqual(posed.status_code, 200, posed.content)
        self.assert_answers("Bracken takes the bone.", dropped, read_by="Bram")

        self.telnet(self.person("Ysmay"), "whisper Hobb=Call him off.")
        refused = emote("Bracken growls.", self.line("Call him off."))
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertNotTold(self.person("Bram"), "Bracken growls.")


class ASceneThatKeepsNoRecord(TheLanternEvening):
    """The same evening, in a scene whose lines are shown once and never stored."""

    def setUp(self) -> None:
        super().setUp()
        # Only a room that is not listed for everybody may hold such a scene.
        profile = self.room().room_profile
        profile.is_public = False
        profile.save(update_fields=["is_public"])
        scene = self.scene()
        scene.privacy_mode = ScenePrivacyMode.EPHEMERAL
        scene.save(update_fields=["privacy_mode"])
        self.watch(*(self.person(name) for name in ("Ysmay", "Hobb", "Bram", "Corin")))

    def assert_shown_to(self, words: str, *, shown: set[str]) -> None:
        for name in ("Ysmay", "Hobb", "Bram", "Corin"):
            with self.subTest(words=words, name=name):
                rows = self.shown_rows(self.person(name), words)
                self.assertEqual(len(rows), 1 if name in shown else 0, rows)
        self.assertFalse(Interaction.objects.filter(content=words).exists())

    def rows_on_the_page_of(self, name: str) -> dict[str, dict[str, Any]]:
        """Every row *name*'s page was sent, by what it says."""
        return {
            kwargs["interaction"][1]["content"]: kwargs["interaction"][1]
            for _args, kwargs in self.mailbox(self.person(name)).calls
            if "interaction" in kwargs
        }

    @tag("regression")
    def test_private_words_are_shown_to_their_audience_alone(self) -> None:
        """Regression for #5778. The page of everybody in the room was sent a ``pemit``, the
        full words of a mutter and table talk. The row says whom it was sent to, so an answer
        goes back to them."""
        GMProfileFactory(account=self.person("Corin").db_account, level=GMLevel.STARTING)
        self.telnet(self.person("Corin"), "pemit Hobb=The wine tastes of almonds.")
        self.assert_shown_to("The wine tastes of almonds.", shown={"Corin", "Hobb"})

        self.mutter("Ysmay", "Hobb", "The vault opens at midnight tonight.")
        self.assert_shown_to("The vault opens at midnight tonight.", shown={"Ysmay", "Hobb"})

        told = self.send("Ysmay", "pose", "deals the cards.", place=self.hearth_pk)
        self.assertTrue(told.success, told.message)
        self.assert_shown_to("deals the cards.", shown={"Ysmay", "Hobb"})

        self.whisper("Ysmay", "Hobb", "Meet me under the bridge.")
        self.assert_shown_to("Meet me under the bridge.", shown={"Ysmay", "Hobb"})

        by_words = self.rows_on_the_page_of("Hobb")
        for words in (
            "The wine tastes of almonds.",
            "The vault opens at midnight tonight.",
            "Meet me under the bridge.",
        ):
            self.assertEqual(
                by_words[words]["receiver_persona_ids"], [self.persona_pk("Hobb")], words
            )
        self.assertEqual(by_words["deals the cards."]["place_id"], self.hearth_pk)

    @tag("regression")
    def test_table_talk_names_the_faces_people_wear(self) -> None:
        """Regression for #5778. Ysmay and Hobb sit down with bare faces and then put on
        masks. The row named the faces they sat down with, and Ysmay's own page was sent her
        line twice."""
        bare = {name: self.persona_pk(name) for name in ("Ysmay", "Hobb")}
        for name, mask in (("Ysmay", "the Stag"), ("Hobb", "the Heron")):
            worn = PersonaFactory(
                character_sheet=self.person(name).sheet_data,
                name=mask,
                persona_type=PersonaType.TEMPORARY,
            )
            self.web(self.person(name), "set_active_persona", persona_id=worn.pk)

        self.telnet(self.person("Ysmay"), "tt deals the cards again.")
        self.assert_shown_to("deals the cards again.", shown={"Ysmay", "Hobb"})
        row = self.rows_on_the_page_of("Hobb")["deals the cards again."]
        self.assertEqual(row["receiver_persona_ids"], [self.persona_pk("Hobb")])
        self.assertNotIn(self.persona_pk("Hobb"), bare.values())

    def test_what_the_room_hears_is_still_shown_to_the_room(self) -> None:
        self.telnet(self.person("Ysmay"), "pose opens the shutters.")
        self.assert_shown_to("opens the shutters.", shown={"Ysmay", "Hobb", "Bram", "Corin"})


class SpeakingAfterDeath(TheLanternEvening):
    """Odo is dead. The web gives him the answer that telnet gives."""

    def setUp(self) -> None:
        super().setUp()
        self.watch(self.person("Odo"), self.person("Bram"))

    def odo_died(self, when: datetime, *, in_scene: Scene | None = None) -> None:
        CharacterVitalsFactory(
            character_sheet=self.person("Odo").sheet_data,
            life_state=CharacterLifeState.DEAD,
            died_at=when,
            died_in_scene=in_scene,
        )

    @tag("regression")
    def test_a_pose_after_the_death_scene_has_closed_is_refused(self) -> None:
        """Regression for #5778. Telnet refused Odo's pose and the web posted it."""
        self.odo_died(timezone.now() - timedelta(days=30))
        self.assertIn(VOICE_SPENT, self.telnet(self.person("Odo"), "pose haunts the hall."))
        refused = self.pose("Odo", "haunts the hearth.")
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(refused.json()["detail"], VOICE_SPENT)
        self.assertNotTold(self.person("Bram"), "haunts")
        self.assertNotShownRow(self.person("Bram"), "haunts")
        self.assertFalse(Interaction.objects.filter(content__contains="haunts").exists())

    def test_a_dead_character_poses_while_the_window_is_open(self) -> None:
        """The scene he died in still runs, so he may still pose."""
        self.odo_died(timezone.now() - timedelta(days=30), in_scene=self.scene())
        posed = self.pose("Odo", "looks down at himself.")
        self.assertEqual(posed.status_code, 201, posed.content)
        self.assertTold(self.person("Bram"), "Odo looks down at himself.")

    def test_a_pose_that_landed_before_is_not_refused_when_it_is_sent_again(self) -> None:
        """A dropped answer makes the page send the same request again;
        the pose is already in the scene, so the answer is that it landed."""
        request = {"client_request_id": str(uuid4())}
        self.assertEqual(self.pose("Odo", "falls.", **request).status_code, 201)
        self.odo_died(timezone.now() - timedelta(days=30))
        again = self.pose("Odo", "falls.", **request)
        self.assertEqual(again.status_code, 200, again.content)
        self.assertTrue(again.json()["replayed"])


class RunningTheSceneFromTheWeb(TheLanternEvening):
    """Who may end the scene, and what a scene started from the room panel is called."""

    #: Who the finish endpoint accepts: the owner, the GM who owns nothing, and staff.
    MAY_END = {"Ysmay": True, "Corin": True, "Marrow": True, "Hobb": False, "Odo": False}

    def room_panel_scene(self, name: str) -> dict[str, Any]:
        """The scene in the room snapshot *name*'s game page is sent."""
        character = self.person(name)
        self.watch(character)
        with patch.object(type(character), "has_account", new_callable=PropertyMock) as has:
            has.return_value = True
            character.send_room_state()
        return self.room_frames(character)[-1]

    def room_frames(self, character: ObjectDB) -> list[dict[str, Any]]:
        return [
            kwargs["room_state"][1]["scene"]
            for _args, kwargs in self.mailbox(character).calls
            if "room_state" in kwargs
        ]

    @tag("regression")
    def test_the_page_and_the_room_panel_say_who_may_end_the_scene(self) -> None:
        """Regression for #5778. The scene page and the room panel carry one flag, and it is
        true for exactly the people whom the finish endpoint accepts."""
        url = f"/api/scenes/{self.scene_pk}/"
        for name, may_end in self.MAY_END.items():
            with self.subTest(name=name):
                page = self.api(self.account_of(self.person(name))).get(url)
                self.assertEqual(page.json()["viewer_can_gm"], may_end)
                self.assertEqual(self.room_panel_scene(name)["viewer_can_gm"], may_end)
        for name, may_end in self.MAY_END.items():
            if may_end:
                continue
            with self.subTest(refused=name):
                ended = self.api(self.account_of(self.person(name))).post(f"{url}finish/")
                self.assertEqual(ended.status_code, 403)
        ended = self.api(self.account_of(self.person("Corin"))).post(f"{url}finish/")
        self.assertEqual(ended.status_code, 200, ended.content)
        self.assertFalse(self.scene().is_active)

    @tag("regression")
    def test_an_edit_of_the_scene_tells_the_room_who_may_end_it(self) -> None:
        """Regression for #5778. The frame that follows an edit replaces the scene in the room
        panel, so it carries the flag as well."""
        with (
            patch.object(self.person("Corin"), "msg") as corin,
            patch.object(self.person("Hobb"), "msg") as hobb,
        ):
            edited = self.api(self.account_of(self.person("Ysmay"))).patch(
                f"/api/scenes/{self.scene_pk}/", {"name": "The Late Hour"}, format="json"
            )
        self.assertEqual(edited.status_code, 200, edited.content)
        for told, may_end in ((corin, True), (hobb, False)):
            frame = told.call_args.kwargs["scene"][1]["scene"]
            self.assertEqual(frame["name"], "The Late Hour")
            self.assertEqual(frame["viewer_can_gm"], may_end)
            self.assertEqual(frame["privacy_mode"], self.scene().privacy_mode)

    @tag("regression")
    def test_the_end_of_a_scene_says_who_has_its_log(self) -> None:
        """Regression for #6123. The page links the log of a scene that ends. Odo only listens
        to a private one, and an ephemeral one keeps no lines."""
        profile = self.room().room_profile
        profile.is_public = False
        profile.save(update_fields=["is_public"])
        ysmay = self.api(self.account_of(self.person("Ysmay")))
        for mode, hobb_reads, odo_reads in (
            (ScenePrivacyMode.PUBLIC, True, True),
            (ScenePrivacyMode.EPHEMERAL, False, False),
            (ScenePrivacyMode.PRIVATE, True, False),
        ):
            scene = self.scene()
            scene.privacy_mode = mode
            scene.is_active, scene.date_finished = True, None
            scene.save()
            with (
                self.subTest(mode=mode),
                patch.object(self.person("Hobb"), "msg") as to_hobb,
                patch.object(self.person("Odo"), "msg") as to_odo,
            ):
                with self.captureOnCommitCallbacks(execute=True):
                    ended = ysmay.post(f"/api/scenes/{self.scene_pk}/finish/")
                self.assertEqual(ended.status_code, 200, ended.content)
                for told, reads in ((to_hobb, hobb_reads), (to_odo, odo_reads)):
                    frame = next(
                        call.kwargs["scene"][1]
                        for call in told.call_args_list
                        if "scene" in call.kwargs
                    )
                    self.assertEqual(frame["action"], "end")
                    self.assertEqual(frame["scene"]["viewer_has_log"], reads)

    @tag("regression")
    def test_a_gm_named_during_the_scene_is_told_at_once(self) -> None:
        """Regression for #5778. Ysmay names Hobb the GM, and his room panel hears of it."""
        hobb = self.person("Hobb")
        GMProfileFactory(account=hobb.db_account)
        self.watch(hobb)
        self.connect_telnet(hobb)
        with patch.object(type(hobb), "has_account", new_callable=PropertyMock) as has:
            has.return_value = True
            told = self.telnet(self.person("Ysmay"), "scene gm Hobb")
        self.assertIn("Hobb is now a GM of this scene.", told)
        frames = self.room_frames(hobb)
        self.assertTrue(frames, "Hobb's room panel was sent nothing")
        self.assertTrue(frames[-1]["viewer_can_gm"])

    @tag("regression")
    def test_a_table_gm_who_comes_late_is_told_at_once(self) -> None:
        """Regression for #5778. Hobb runs a table that Ysmay belongs to. Joining the running
        scene makes him its GM, and his room panel hears of it."""
        hobb = self.person("Hobb")
        table = GMTableFactory(gm=GMProfileFactory(account=hobb.db_account))
        GMTableMembershipFactory(
            table=table, persona=active_persona_for_sheet(self.person("Ysmay").sheet_data)
        )
        self.watch(hobb)
        self.connect_telnet(hobb)
        with patch.object(type(hobb), "has_account", new_callable=PropertyMock) as has:
            has.return_value = True
            self.telnet(hobb, "scene start")
        self.assertTrue(self.scene().is_gm(hobb.db_account))
        frames = self.room_frames(hobb)
        self.assertTrue(frames, "Hobb's room panel was sent nothing")
        self.assertTrue(frames[-1]["viewer_can_gm"])

    @tag("regression")
    def test_a_scene_started_with_a_name_keeps_it(self) -> None:
        """Regression for #5778. The name that was sent was dropped for "Scene at" and the
        room. A scene started without one is still named after the room."""
        for sent, called in (
            ("Ysmay scene at The Yard", "Ysmay scene at The Yard"),
            ("", "Scene at The Yard"),
        ):
            with self.subTest(sent=sent):
                yard = self.make_room("The Yard")
                ysmay = self.person("Ysmay")
                ysmay.location = yard
                ysmay.save()
                started = self.api(self.account_of(ysmay)).post(
                    "/api/scenes/",
                    {"location_id": yard.pk, **({"name": sent} if sent else {})},
                    format="json",
                    headers={"X-Character-ID": str(ysmay.pk)},
                )
                self.assertEqual(started.status_code, 201, started.content)
                self.assertEqual(started.json()["name"], called)
                self.assertEqual(Scene.objects.active_for_room(yard).get().name, called)

    def test_the_request_of_the_room_panel_names_the_scene_after_the_room(self) -> None:
        """The panel's button sends the room and no name. Ysmay starts a scene in the Yard that
        way, and her page then reads "Scene at" and the room's name back from the server."""
        yard = self.make_room("The Yard")
        ysmay = self.person("Ysmay")
        ysmay.location = yard
        ysmay.save()
        client = self.api(self.account_of(ysmay))
        playing = {"X-Character-ID": str(ysmay.pk)}
        started = client.post(
            "/api/scenes/", {"location_id": yard.pk}, format="json", headers=playing
        )
        self.assertEqual(started.status_code, 201, started.content)

        read = client.get(f"/api/scenes/{started.json()['id']}/", headers=playing)
        self.assertEqual(read.status_code, 200, read.content)
        self.assertEqual(read.json()["name"], "Scene at The Yard")
        self.assertEqual(read.json()["location"], {"id": yard.pk, "name": "The Yard"})
