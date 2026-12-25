"""A line that opens with ``@`` and a person's full name is addressed to them (#5703).

The rule, from the issue: after ``@``, the longest name of somebody here that the line spells
out in full is the target; when none fits, ``@`` reads one word; a list still works. Someone
the player cannot see is nobody. It covers ``pose``, ``say``, ``emit`` and ``tt``, typed on
telnet and sent by the web composer, which names its targets in ``target_names``.
"""

from __future__ import annotations

import uuid

from django.test import tag
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi

from evennia_extensions.models import RoomProfile
from integration_tests.harness import JourneyCase
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.scenes.factories import PlaceFactory, SceneFactory
from world.scenes.models import Interaction
from world.scenes.mute_services import set_mute
from world.scenes.name_search import worn_persona
from world.scenes.persona_display import resolve_display_for_viewer
from world.scenes.place_services import join_place
from world.scenes.services import create_mask, set_active_persona

VERBS = ("pose", "say", "emit", "tt")


class _HallCase(JourneyCase):
    """Wren types in a hall where a scene runs; Ser Aldric and Nyx have joined it."""

    def setUp(self) -> None:
        super().setUp()
        self.hall = self.make_room("The Long Hall")
        self.cellar = self.make_room("The Cellar")
        self.wren = self.make_player("Wren", room=self.hall)
        self.aldric = self.make_player("Ser Aldric", room=self.hall)
        self.nyx = self.make_player("Nyx", room=self.hall)
        self.scene = SceneFactory(room=self.hall)
        profile, _ = RoomProfile.objects.get_or_create(objectdb=self.hall)
        self.table = PlaceFactory(name="The High Table", room=profile)
        for character in (self.wren, self.aldric, self.nyx):
            join_place(place=self.table, persona=character.sheet_data.primary_persona)
            self.telnet(character, "pose arrives.")
        self.watch(self.wren, self.nyx)

    def last_row(self) -> Interaction:
        return self.scene.interactions.order_by("pk").last()

    def targets(self) -> list[str]:
        return [persona.name for persona in self.last_row().target_personas.all()]

    def typed(self, line: str) -> tuple[str, str, list[str]]:
        """What Wren is told, the line recorded, and who it is addressed to."""
        before = self.last_row().pk
        told = strip_ansi(self.telnet(self.wren, line))
        row = self.last_row()
        if row.pk == before:
            return told, "", []
        return told, row.content, self.targets()

    def sent(self, name: str) -> list[tuple[bool, str | None, list[str]]]:
        """What the web composer gets back, and who is addressed, naming ``name``."""
        posted = self.posted(f"@{name} nods.", target_names=[name])
        return [(done, refusal, targets) for done, refusal, _, targets in posted]

    def posted(self, text: str, **named: list[str]) -> list[tuple[bool, str | None, str, list]]:
        """What the web composer gets back, the line recorded and who is addressed: the scene
        pose over REST, then the pose, the table talk and the say it sends on the socket."""
        response = self.api(self.account_of(self.wren)).post(
            "/api/interactions/submit-pose/",
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.wren.sheet_data.primary_persona.pk,
                "scene_id": self.scene.pk,
                "content": text,
                **named,
            },
            format="json",
        )
        done = response.status_code == 201
        answers = [(done, response.data.get("detail"), self.last_row().content, self.targets())]
        for key, extra in (("pose", {}), ("pose", {"place": self.table.pk}), ("say", {})):
            detail = self.web(
                self.wren,
                key,
                text=text,
                client_request_id=str(uuid.uuid4()),
                **named,
                **extra,
            ).detail
            row = self.last_row()
            answers.append((detail.success, detail.message, row.content, self.targets()))
        return answers

    def conceal(self, character: ObjectDB) -> None:
        category = ConditionCategoryFactory(name="Concealed", conceals_from_perception=True)
        ConditionInstanceFactory(
            target=character, condition=ConditionTemplateFactory(name="Hidden", category=category)
        )

    def wear_mask(self, character: ObjectDB, name: str) -> str:
        """``character`` puts on a mask called ``name``; what Wren sees them called."""
        mask = create_mask(character.sheet_data, name=name)
        shown, _ = resolve_display_for_viewer(mask, viewer_sheet=self.wren.sheet_data)
        return shown


@tag("regression")
class AddressingByFullNameJourneys(_HallCase):
    """Regression for #5703. ``@Ser Aldric nods.`` was read as ``@Ser``, who is nobody."""

    def test_a_typed_full_name_is_the_target_and_every_other_word_is_kept(self) -> None:
        """Regression for #5703. Telnet lost "Aldric" and addressed nobody."""
        for verb in VERBS:
            with self.subTest(verb=verb):
                _, content, targets = self.typed(f"{verb} @Ser Aldric nods.")
                self.assertEqual((content, targets), ("nods.", ["Ser Aldric"]))
                _, content, targets = self.typed(f"{verb} @ser aldric, @Nyx nod.")
                self.assertEqual(content, "nod.")
                self.assertCountEqual(targets, ["Ser Aldric", "Nyx"])

    def test_a_name_that_runs_into_punctuation_addresses_nobody(self) -> None:
        """Regression for #5703. The line lost "Ser". It is posted as it was typed, as the line
        with a one-word name always was."""
        for line in ("@Ser Aldric's sword gleams.", "@Nyx's sword gleams."):
            for verb in VERBS:
                with self.subTest(verb=verb, line=line):
                    _, content, targets = self.typed(f"{verb} {line}")
                    self.assertEqual((content, targets), (line, []))
            # The composer reads no name in it, so what it sends has no ``target_names``.
            with self.subTest(verb="web", line=line):
                self.assertEqual(self.posted(line), [(True, None, line, [])] * 4)

    def test_the_web_names_the_same_person(self) -> None:
        """Regression for #5703. A say sent by the web carried no target at all."""
        self.assertEqual(self.sent("Ser Aldric"), [(True, None, ["Ser Aldric"])] * 4)

    def test_a_mask_is_addressed_by_the_words_the_viewer_sees(self) -> None:
        """Regression for #5703. The suggestions insert the words the room list shows."""
        shown = self.wear_mask(self.aldric, "Grey Mask")
        self.assertIn("wearing a Grey Mask", shown)
        join_place(place=self.table, persona=worn_persona(self.aldric))
        self.telnet(self.aldric, "pose bows.")
        for name in ("Grey Mask", shown):
            with self.subTest(name=name):
                _, content, targets = self.typed(f"pose @{name} nods.")
                self.assertEqual((content, targets), ("nods.", ["Grey Mask"]))
                self.assertEqual(self.sent(name), [(True, None, ["Grey Mask"])] * 4)

    def test_a_line_the_person_cannot_receive_is_refused_before_the_room_hears_it(self) -> None:
        """Regression for #5703. The room heard the line, then the writer was told it was kept."""
        self.make_player("Old Marrow", room=self.hall)
        refusals = {
            "pose": "Old Marrow has not joined the scene yet.",
            "say": "Old Marrow has not joined the scene yet.",
            "emit": "Old Marrow has not joined the scene yet.",
            "tt": "Old Marrow is across the room and will not see table talk.",
        }
        for verb, refusal in refusals.items():
            with self.subTest(verb=verb):
                told, content, _ = self.typed(f"{verb} @Old Marrow hush, {verb}ing now.")
                self.assertIn(refusal, told)
                self.assertNotIn("ing now", told + self.said(self.nyx))
                self.assertEqual(content, "")

    def test_a_private_line_the_person_cannot_receive_is_heard_by_nobody(self) -> None:
        """Regression for a whisper and a mutter that were delivered, then refused.

        Aldric has muted Wren, so a line to him is refused, as a pose to him is.
        """
        self.watch(self.aldric)
        set_mute(
            owner=self.account_of(self.aldric).player_data,
            muted_persona=self.wren.sheet_data.primary_persona,
            ic=True,
            ooc=False,
        )
        lines = {
            "pose": "pose @Ser Aldric quietly, meet me.",
            "whisper": "whisper Ser Aldric=quietly, meet me.",
            "mutter": "mutter Ser Aldric=quietly, meet me.",
        }
        for verb, line in lines.items():
            with self.subTest(verb=verb):
                heard = {who: self.said(who) for who in (self.aldric, self.nyx)}
                told, content, _ = self.typed(line)
                self.assertIn("The selected target is unavailable for this interaction.", told)
                self.assertEqual(content, "")
                for who, before in heard.items():
                    self.assertEqual(self.said(who), before)
                self.assertNotIn("meet", told)

    def test_a_malformed_list_of_names_addresses_nobody(self) -> None:
        """Regression for #5703. A socket leaves ``target_names`` unchecked."""
        for key in ("say", "pose"):
            for names in ([5, None], 7, "Nyx"):
                with self.subTest(key=key, names=names):
                    detail = self.web(self.wren, key, text="hm.", target_names=names).detail
                    self.assertTrue(detail.success)
                    self.assertEqual(self.targets(), [])

    def test_two_names_of_one_person_address_them_once(self) -> None:
        """Regression for #5703. The second name wrote the same target row twice."""
        create_mask(self.wren.sheet_data, name="Grey Mask")
        self.telnet(self.wren, "pose arrives masked.")
        _, content, targets = self.typed("pose @Wren, @Grey Mask, @Grey Mask takes stock.")
        self.assertEqual((content, targets), ("takes stock.", ["Grey Mask"]))


@tag("regression")
class SomeoneUnseenReadsAsNobodyJourneys(_HallCase):
    """Regression for #5703. A name the player could not have seen reads as a name not there."""

    def outcomes(self, name: str) -> dict[str, object]:
        """Everything Wren can read of naming ``name``, on telnet by each verb and on the web."""
        read: dict[str, object] = {verb: self.typed(f"{verb} @{name} nods.") for verb in VERBS}
        read["in a list"] = self.typed(f"pose @Nyx, @{name} nod.")
        read["web"] = self.sent(name)
        return read

    def assertReadsAsNobody(self, character: ObjectDB, unseen: str) -> None:  # noqa: N802
        """``character``'s real name answers as it does once they are nowhere at all."""
        name = character.db_key
        with self.subTest(unseen=unseen, name=name):
            here = self.outcomes(name)
            character.location = None
            self.assertEqual(here, self.outcomes(name))
            self.assertEqual(here["web"], [(True, None, [])] * 4)

    def test_someone_hidden(self) -> None:
        """Regression for #5703. Hidden, by a name of two words and by one of one word."""
        self.conceal(self.aldric)
        self.assertReadsAsNobody(self.aldric, "hidden")
        self.conceal(self.nyx)
        self.assertReadsAsNobody(self.nyx, "hidden")

    def test_someone_hidden_who_has_not_joined_the_scene(self) -> None:
        """Regression for #5703. Hidden, and with no pose in the scene yet."""
        lurker = self.make_player("Old Marrow", room=self.hall)
        self.assertIn(
            "Old Marrow has not joined the scene yet.", self.typed("pose @Old Marrow nods.")[0]
        )
        self.conceal(lurker)
        self.assertReadsAsNobody(lurker, "hidden")

    def test_someone_masked_by_their_real_name(self) -> None:
        """Regression for #5703. The real name under a mask, with the mask in plain sight."""
        self.wear_mask(self.aldric, "Grey Mask")
        self.telnet(self.aldric, "pose bows.")
        self.assertReadsAsNobody(self.aldric, "masked")

    def test_a_mask_taken_off(self) -> None:
        """Regression for #5703. The mask's name, once Ser Aldric is bare-faced again."""
        self.wear_mask(self.aldric, "Grey Mask")
        set_active_persona(self.aldric.sheet_data, self.aldric.sheet_data.primary_persona)
        here = self.outcomes("Grey Mask")
        self.aldric.location = None
        self.assertEqual(here, self.outcomes("Grey Mask"))

    def test_someone_in_another_room(self) -> None:
        """Regression for #5703."""
        self.aldric.location = self.cellar
        self.assertReadsAsNobody(self.aldric, "in another room")
