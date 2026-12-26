"""Journeys for the Rite of Honors typed as a ``ritual`` line (#3466, #5350).

Ysmay witnessed Hobb's deed and holds a favor token of the Shroudwatch Academy. She types
``ritual Rite of Honors honoree=<name> deed=<id> title=<text> body=<text>`` to amplify it, or
``... event=<id> name=<text> ...`` to establish a deed the event never recorded for him.
"""

from __future__ import annotations

from django.test import override_settings, tag

from integration_tests.harness import JourneyCase
from world.character_creation.constants import SHROUDWATCH_ACADEMY_NAME
from world.currency.services import mint_favor_token
from world.magic.factories import CharacterAuraFactory, place_in_active_scene
from world.scenes.factories import InteractionFactory, PersonaFactory, SceneFactory
from world.societies.constants import DeedKnowledgeSource
from world.societies.factories import (
    LegendEntryFactory,
    LegendEventFactory,
    LegendLevelCalibrationFactory,
    OrganizationFactory,
)
from world.societies.knowledge_services import grant_deed_knowledge
from world.societies.models import LegendEntry, LegendHonor
from world.societies.seeds import ensure_rite_of_honors_ritual


@override_settings(SEED_SAMPLE_CONTENT=True)
class HonoringADeed(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.rite = ensure_rite_of_honors_ritual()
        academy = OrganizationFactory(name=SHROUDWATCH_ACADEMY_NAME)
        LegendLevelCalibrationFactory(
            level=0, honor_hares_required=1, honor_value_added=10, deed_title_threshold=100
        )
        self.hall = self.make_room("The Hall")
        self.ysmay = self.make_player("Ysmay", room=self.hall)
        self.hobb = self.make_player("Hobb", room=self.hall)
        self.ysmay_persona = self.ysmay.sheet_data.primary_persona
        self.hobb_persona = self.hobb.sheet_data.primary_persona
        # The performer needs a magical profile or the ritual is refused outright.
        CharacterAuraFactory(character=self.ysmay.sheet_data)
        scene = SceneFactory()
        event = LegendEventFactory(base_value=100, scene=scene)
        self.deed = LegendEntryFactory(
            persona=self.hobb_persona, event=event, base_value=20, earned_at_level=0
        )
        grant_deed_knowledge(
            deed=self.deed, personas=[self.ysmay_persona], source=DeedKnowledgeSource.WITNESSED
        )
        # Another event, with someone else's deed, that both of them witnessed and that has
        # nothing yet for Hobb: the ground to establish a deed on.
        self.establish_event = LegendEventFactory(base_value=100, scene=scene)
        LegendEntryFactory(
            persona=PersonaFactory(), event=self.establish_event, base_value=10, earned_at_level=0
        )
        InteractionFactory(persona=self.ysmay_persona, scene=scene)
        InteractionFactory(persona=self.hobb_persona, scene=scene)
        mint_favor_token(academy, self.ysmay.sheet_data, provenance_note="A deed done")

    @tag("regression")
    def test_the_room_hears_the_honor(self) -> None:
        """Regression for #5827. The words went into the scene and nobody there was sent them."""
        place_in_active_scene(self.ysmay.sheet_data, self.hobb.sheet_data)
        self.watch(self.hobb)
        self.connect_telnet(self.hobb)
        with self.captureOnCommitCallbacks(execute=True):
            self.telnet(
                self.ysmay,
                f"ritual Rite of Honors honoree=Hobb deed={self.deed.pk} "
                "title=A Great Deed body=They fought bravely and won",
            )
        self.assertShownRow(self.hobb, "They fought bravely and won")
        self.assertTold(self.hobb, "Ysmay: They fought bravely and won")

    def test_a_witnessed_deed_is_amplified_by_its_number(self) -> None:
        self.telnet(
            self.ysmay,
            f"ritual Rite of Honors honoree=Hobb deed={self.deed.pk} "
            "title=A Great Deed body=They fought bravely and won",
        )
        honor = LegendHonor.objects.get()
        self.assertEqual(honor.deed_id, self.deed.pk)
        self.assertEqual(honor.honorer_id, self.ysmay_persona.pk)

    def test_the_honoree_must_be_a_name_that_exists_and_names_one_person(self) -> None:
        told = self.telnet(
            self.ysmay,
            f"ritual Rite of Honors honoree=NoSuchPersonAtAll deed={self.deed.pk} title=T body=B",
        )
        self.assertIn("'NoSuchPersonAtAll' not found.", told)
        self.assertEqual(LegendHonor.objects.count(), 0)

    def test_two_people_with_one_persona_name_are_never_guessed_between(self) -> None:
        twin = PersonaFactory()
        twin.name = "Hobb"
        twin.save(update_fields=["name"])
        told = self.telnet(
            self.ysmay,
            f"ritual Rite of Honors honoree=Hobb deed={self.deed.pk} title=T body=B",
        )
        self.assertNotIn("You honor", told)
        self.assertEqual(LegendHonor.objects.count(), 0)

    def test_an_honoree_who_is_not_the_deeds_own_is_refused(self) -> None:
        told = self.telnet(
            self.ysmay,
            f"ritual Rite of Honors honoree=Ysmay deed={self.deed.pk} title=T body=B",
        )
        self.assertIn("honoree= must name the deed's own persona", told)
        self.assertEqual(LegendHonor.objects.count(), 0)

    def test_a_deed_that_is_no_number_or_a_body_left_out_is_refused(self) -> None:
        told = self.telnet(
            self.ysmay, "ritual Rite of Honors honoree=Hobb deed=notanumber title=T body=B"
        )
        self.assertIn("'notanumber' not found.", told)
        told = self.telnet(
            self.ysmay, f"ritual Rite of Honors honoree=Hobb deed={self.deed.pk} title=T"
        )
        self.assertIn("Usage: ritual Rite of Honors", told)
        self.assertEqual(LegendHonor.objects.count(), 0)

    @tag("regression")
    def test_the_usage_line_names_the_rite_as_staff_named_it(self) -> None:
        """Regression for #5662. The line told her to type a rite that no longer exists."""
        self.rite.name = "Words for the Brave"
        self.rite.save()
        told = self.telnet(
            self.ysmay, f"ritual Words for the Brave honoree=Hobb deed={self.deed.pk} title=T"
        )
        self.assertIn("Usage: ritual Words for the Brave honoree=<name>", told)
        self.assertEqual(LegendHonor.objects.count(), 0)

    def test_an_event_with_a_deed_title_establishes_a_deed_for_the_honoree(self) -> None:
        deeds_before = LegendEntry.objects.count()
        self.telnet(
            self.ysmay,
            f"ritual Rite of Honors honoree=Hobb event={self.establish_event.pk} "
            "name=He Held the Door title=A Great Deed body=They fought bravely and won",
        )
        honor = LegendHonor.objects.get()
        self.assertTrue(honor.established_deed)
        self.assertEqual(LegendEntry.objects.count(), deeds_before + 1)
        new_deed = LegendEntry.objects.get(pk=honor.deed_id)
        self.assertEqual(new_deed.title, "He Held the Door")
        self.assertEqual(new_deed.persona_id, self.hobb_persona.pk)

    def test_a_deed_and_an_event_together_or_neither_are_refused(self) -> None:
        both = self.telnet(
            self.ysmay,
            f"ritual Rite of Honors honoree=Hobb deed={self.deed.pk} "
            f"event={self.establish_event.pk} name=T title=T body=B",
        )
        self.assertIn("not both", both)
        neither = self.telnet(self.ysmay, "ritual Rite of Honors honoree=Hobb title=T body=B")
        self.assertIn("Give either deed=", neither)
        titled = self.telnet(
            self.ysmay,
            f"ritual Rite of Honors honoree=Hobb deed={self.deed.pk} name=T title=T body=B",
        )
        self.assertIn("name=<text> only makes sense together with event=<event>", titled)
        self.assertEqual(LegendHonor.objects.count(), 0)
