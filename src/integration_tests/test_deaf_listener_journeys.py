"""A deaf listener hears speech with its words garbled away (#5350, Task 40).

Journey row: "A deaf listener gets a say with its words garbled away" in
``docs/testing/journeys.md``. Deafness has degrees: a listener with no hearing is told
``"..."``, one with partial hearing is told the words garbled at the band her hearing level
maps to (``SpeechFollowingBand`` rows), and a way of following speech (lip reading, an
``Application`` marked ``follows_speech``) lets her follow the words, until a condition
nullifies it and she drops back to her hearing alone. A pose reaches her whole. A whisper to her
and a mutter that names her are speech too: the same hearing grades them, on telnet, in the
live frame and in the stored read, and a mutter's fragment is graded for the bystanders.
"""

from __future__ import annotations

from typing import Any

from django.test import override_settings
from evennia.objects.models import ObjectDB

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.conditions.constants import DurationType, FoundationalCapability
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import CapabilityType
from world.conditions.services import apply_condition
from world.mechanics.constants import WayOfPerceiving
from world.mechanics.models import Application
from world.scenes.constants import ScenePrivacyMode
from world.scenes.models import Interaction, Scene
from world.species.factories import LanguageFactory
from world.species.language_constants import Fluency
from world.species.models import SpeechFollowingBand
from world.traits.factories import ensure_level_ladder
from world.traits.models import CharacterTraitValue, Trait, TraitCategory, TraitType
from world.vitals.seeds import ensure_foundational_capabilities

TEXT = "The vault is open"


def lower(character: ObjectDB, capability: str, tenths: int) -> None:
    """Take ``tenths`` of a level off ``capability`` for ``character``, by a condition."""
    template = ConditionTemplateFactory(
        name=f"Lowered {capability} {tenths} for {character.key}",
        default_duration_type=DurationType.UNTIL_CURED,
        default_duration_value=0,
    )
    ConditionCapabilityEffectFactory(
        condition=template,
        capability=CapabilityType.objects.get(name=capability),
        level_tenths=-tenths,
    )
    apply_condition(character, template)


class DeafListenerHearsNoWords(JourneyCase):
    """Ysmay speaks in the Hall to Hobb who hears, Dorran who is deaf and Wren who is half deaf."""

    def setUp(self) -> None:
        super().setUp()
        ensure_level_ladder()
        with override_settings(SEED_SAMPLE_CONTENT=True):
            ensure_foundational_capabilities()
        # Half a level of hearing follows speech no better than broken; more than that, in full.
        SpeechFollowingBand.objects.create(up_to_level_tenths=5, band=Fluency.BROKEN.value)
        self.hall = self.make_room("The Hall")
        self.ysmay = self.make_player("Ysmay", room=self.hall)
        self.hobb = self.make_player("Hobb", room=self.hall)
        self.dorran = self.make_player("Dorran", room=self.hall)
        self.wren = self.make_player("Wren", room=self.hall)
        lower(self.dorran, FoundationalCapability.HEARING, 10)
        lower(self.wren, FoundationalCapability.HEARING, 5)
        self.watch(self.hobb, self.dorran, self.wren)

    def feed_of(self, character: ObjectDB) -> list[dict[str, Any]]:
        """The interactions of the scene as ``character``'s own account reads them."""
        scene = Scene.objects.get()
        response = self.api(character.db_account).get(f"/api/interactions/?scene={scene.pk}")
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        return data["results"] if isinstance(data, dict) else data

    def stored_line(self, character: ObjectDB) -> str:
        said = [row for row in self.feed_of(character) if row["mode"] == "say"]
        self.assertEqual(len(said), 1, said)
        return said[0]["content"]

    def lip_reading(self, character: ObjectDB):
        """A lip-reading capability, an application that follows speech by it, and one level
        of it for ``character``."""
        capability = CapabilityTypeFactory(name="lip_reading", innate_level_tenths=0)
        Application.objects.create(
            name="Lip Reading",
            capability=capability,
            way_of_perceiving=WayOfPerceiving.FOLLOWS_SPEECH,
        )
        template = ConditionTemplateFactory(
            name=f"Reads lips {character.key}",
            default_duration_type=DurationType.UNTIL_CURED,
            default_duration_value=0,
        )
        ConditionCapabilityEffectFactory(condition=template, capability=capability, level_tenths=10)
        apply_condition(character, template)
        return capability

    def test_a_say_in_the_rooms_own_tongue_reaches_each_listener_by_how_she_hears(self) -> None:
        self.telnet(self.ysmay, "scene start")
        told = self.telnet(self.ysmay, f"say {TEXT}")

        self.assertIn(f'You say "{TEXT}"', told)
        self.assertTold(self.hobb, f'Ysmay says "{TEXT}"')
        deaf = self.said(self.dorran)
        self.assertIn('Ysmay says "..."', deaf)
        self.assertNotIn("vault", deaf)
        half = self.said(self.wren)
        self.assertIn("Ysmay says", half)
        self.assertNotIn(TEXT, half)
        self.assertIn("...", half)

    def test_the_stored_say_reads_the_same_to_each_listener_over_the_api(self) -> None:
        self.telnet(self.ysmay, "scene start")
        self.telnet(self.ysmay, f"say {TEXT}")

        self.assertEqual(self.stored_line(self.hobb), TEXT)
        self.assertEqual(self.stored_line(self.dorran), "...")
        partly = self.stored_line(self.wren)
        self.assertNotEqual(partly, TEXT)
        self.assertNotEqual(partly, "...")
        self.assertEqual(self.stored_line(self.ysmay), TEXT)

    def test_a_way_of_following_speech_gives_the_words_back_until_it_is_nullified(self) -> None:
        self.lip_reading(self.dorran)
        self.telnet(self.ysmay, "scene start")

        self.telnet(self.ysmay, f"say {TEXT}")
        self.assertIn(f'Ysmay says "{TEXT}"', self.said(self.dorran))
        self.assertEqual(self.stored_line(self.dorran), TEXT)

        # A condition takes the lip reading away: she is left on her hearing alone.
        lower(self.dorran, "lip_reading", 10)
        self.telnet(self.ysmay, f"say {TEXT} again")
        self.assertIn('Ysmay says "..."', self.said(self.dorran))
        self.assertNotIn("again", self.said(self.dorran))

    def test_the_same_holds_in_a_tongue_both_listeners_know(self) -> None:
        trait = Trait.objects.create(
            name="Khatic", trait_type=TraitType.LANGUAGE, category=TraitCategory.GENERAL
        )
        LanguageFactory(name="Khatic", trait=trait)
        for person in (self.ysmay, self.hobb, self.dorran, self.wren):
            CharacterTraitValue.objects.update_or_create(
                character=person.sheet_data, trait=trait, defaults={"value": 100}
            )
        self.telnet(self.ysmay, "scene start")

        self.telnet(self.ysmay, f"say (Khatic) {TEXT}")

        self.assertTold(self.hobb, f'Ysmay says in Khatic, "{TEXT}"')
        deaf = self.said(self.dorran)
        self.assertIn('Ysmay says in Khatic, "..."', deaf)
        self.assertNotIn("vault", deaf)
        half = self.said(self.wren)
        self.assertNotIn(TEXT, half)
        self.assertIn("Ysmay says in Khatic,", half)
        self.assertEqual(self.stored_line(self.dorran), "...")

    def test_a_pose_reaches_the_deaf_listener_whole(self) -> None:
        self.telnet(self.ysmay, "scene start")

        self.telnet(self.ysmay, "pose nods toward the vault door.")

        self.assertTold(self.dorran, "nods toward the vault door.")
        poses = [row for row in self.feed_of(self.dorran) if row["mode"] == "pose"]
        self.assertTrue(any("nods toward the vault door." in row["content"] for row in poses))

    def test_the_live_frame_the_browser_is_pushed_reads_as_the_telnet_line_does(self) -> None:
        self.telnet(self.ysmay, "scene start")

        self.telnet(self.ysmay, f"say {TEXT}")

        self.assertShownRow(self.hobb, TEXT)
        self.assertNotShownRow(self.dorran, "vault")
        self.assertShownRow(self.dorran, "...")
        self.assertNotShownRow(self.wren, TEXT)
        self.assertShownRow(self.wren, "...")

    def test_an_ephemeral_scene_grades_the_pushed_say_the_same_way(self) -> None:
        RoomProfileFactory(objectdb=self.hall, is_public=False)
        self.telnet(self.ysmay, "scene start")
        scene = Scene.objects.get()
        scene.privacy_mode = ScenePrivacyMode.EPHEMERAL
        scene.save(update_fields=["privacy_mode"])

        self.telnet(self.ysmay, f"say {TEXT}")

        self.assertShownRow(self.hobb, TEXT)
        self.assertNotShownRow(self.dorran, "vault")
        self.assertShownRow(self.dorran, "...")
        self.assertEqual(list(Interaction.objects.values_list("content", flat=True)), [])


class DeafListenerIsWhisperedAndMuttered(DeafListenerHearsNoWords):
    """Ysmay whispers and mutters to Hobb who hears, Dorran who is deaf and Wren half deaf."""

    def rows_of(self, character: ObjectDB, mode: str) -> list[str]:
        return [row["content"] for row in self.feed_of(character) if row["mode"] == mode]

    def test_a_whisper_reaches_the_receiver_by_how_she_hears(self) -> None:
        self.telnet(self.ysmay, "scene start")

        self.telnet(self.ysmay, f"whisper Hobb={TEXT}")
        self.telnet(self.ysmay, f"whisper Dorran={TEXT}")
        self.telnet(self.ysmay, f"whisper Wren={TEXT}")

        self.assertIn(TEXT, self.said(self.hobb))
        deaf = self.said(self.dorran)
        self.assertIn("...", deaf)
        self.assertNotIn("vault", deaf)
        half = self.said(self.wren)
        self.assertNotIn(TEXT, half)
        self.assertIn("...", half)

    def test_the_whispers_live_frame_and_stored_read_agree_with_the_telnet_line(self) -> None:
        self.telnet(self.ysmay, "scene start")
        self.telnet(self.ysmay, f"whisper Hobb={TEXT}")
        self.telnet(self.ysmay, f"whisper Dorran={TEXT}")

        self.assertShownRow(self.hobb, TEXT)
        self.assertNotShownRow(self.dorran, "vault")
        self.assertShownRow(self.dorran, "...")
        self.assertEqual(self.rows_of(self.hobb, "whisper"), [TEXT])
        self.assertEqual(self.rows_of(self.dorran, "whisper"), ["..."])
        # The writer reads what she wrote, and a pose still reaches the deaf receiver whole.
        self.assertEqual(self.rows_of(self.ysmay, "whisper"), [TEXT, TEXT])

    def test_a_mutter_reaches_each_receiver_by_how_she_hears_and_the_fragment_the_room(
        self,
    ) -> None:
        self.telnet(self.ysmay, "scene start")

        self.telnet(self.ysmay, f"mutter Hobb,Dorran={TEXT}")

        self.assertIn(TEXT, self.said(self.hobb))
        deaf = self.said(self.dorran)
        self.assertIn("...", deaf)
        self.assertNotIn("vault", deaf)
        self.assertShownRow(self.hobb, TEXT)
        self.assertNotShownRow(self.dorran, "vault")
        self.assertNotIn(TEXT, " ".join(self.rows_of(self.dorran, "mutter")))
        self.assertIn(TEXT, self.rows_of(self.hobb, "mutter"))

    def test_a_mutters_fragment_is_graded_for_a_deaf_bystander(self) -> None:
        self.telnet(self.ysmay, "scene start")

        self.telnet(self.ysmay, f"mutter Hobb={TEXT}")

        self.assertNotIn("vault", self.said(self.dorran))
        self.assertNotIn("vault", " ".join(self.rows_of(self.dorran, "mutter")))
