"""A stored roll keeps the face it was rolled under, whatever its Interaction holds (#5373)."""

from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.serializers import CheckLineSerializer, roller_personas
from world.checks.services import record_consequence_outcome
from world.checks.types import ModifierBreakdown
from world.scenes.constants import PersonaType
from world.scenes.factories import InteractionFactory, PersonaFactory
from world.scenes.services import set_active_persona


@tag("regression")
class RollFaceRegressionTests(TestCase):
    def test_a_roll_on_a_row_without_the_roller_keeps_the_face_worn_then(self) -> None:
        """Regression for #5373."""
        sheet = CharacterSheetFactory()
        mask = PersonaFactory(
            character_sheet=sheet, name="<Mask>", persona_type=PersonaType.TEMPORARY
        )
        # A row neither written by nor aimed at the roller, as a narrator's combat row is.
        interaction = InteractionFactory()
        set_active_persona(sheet, mask)
        outcome = record_consequence_outcome(
            sheet,
            CheckTypeFactory(),
            None,
            None,
            ModifierBreakdown(),
            combat_interaction=interaction,
        )
        set_active_persona(sheet, sheet.primary_persona)

        stored = CheckLineSerializer(outcome).data
        fed = roller_personas([outcome], interaction)[outcome.pk]

        self.assertEqual(stored["roller_name"], "<Mask>")
        self.assertEqual(stored["roller_persona_id"], mask.pk)
        self.assertEqual(fed, mask)
