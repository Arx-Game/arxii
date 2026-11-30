"""A character who leaves the world while a place is being read (#3771)."""

from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.factories import ConditionTemplateFactory
from world.magic.constants import PlaceStage
from world.magic.factories import AffinityInteractionFactory
from world.magic.services.place_conditions import _wanted_stage


class DepartedCharacterPlaceStageTests(TestCase):
    @tag("regression")
    def test_a_character_with_no_location_reads_the_first_stage(self) -> None:
        """Regression for #3771. The cast card raised while the character was leaving."""
        sheet = CharacterSheetFactory()
        sheet.character.location = None
        pairing = AffinityInteractionFactory(
            place_condition=ConditionTemplateFactory(),
            fortified_condition=ConditionTemplateFactory(),
        )

        self.assertEqual(_wanted_stage(sheet, pairing, None), PlaceStage.FIRST)
