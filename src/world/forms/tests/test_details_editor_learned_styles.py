"""The details editor offers a learned hair or eye choice only to a character who knows it."""

from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.forms.factories import FormTraitFactory, FormTraitOptionFactory
from world.forms.models import PersonaTraitDescriptor
from world.forms.services import learn_style
from world.forms.services.details_editor import (
    TraitEdit,
    UnknownDetail,
    edit_details,
    read_details_editor,
)
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory


@tag("regression")
class LearnedStyleInDetailsEditorTests(TestCase):
    """Regression for #5403."""

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.persona = PersonaFactory(
            character_sheet=self.sheet, persona_type=PersonaType.ESTABLISHED
        )
        self.hair = FormTraitFactory(name="hair_color", display_name="<Hair Color>")
        self.plain = FormTraitOptionFactory(trait=self.hair, name="plain", display_name="<Plain>")
        self.taught = FormTraitOptionFactory(
            trait=self.hair, name="taught", display_name="<Taught>", requires_teaching=True
        )

    def _offered(self) -> list[int]:
        state = read_details_editor(self.sheet, persona_id=self.persona.pk)
        (row,) = [row for row in state.traits if row.trait_id == self.hair.pk]
        return [choice.id for choice in row.options]

    def _save(self, option_id: int) -> None:
        edit_details(
            self.sheet,
            persona_id=self.persona.pk,
            claims={},
            traits=[TraitEdit(trait_id=self.hair.pk, option_id=option_id, sends_option=True)],
        )

    def test_unknown_learned_choice_is_neither_offered_nor_saved(self) -> None:
        """Regression for #5403."""
        self.assertEqual(self._offered(), [self.plain.pk])
        with self.assertRaises(UnknownDetail):
            self._save(self.taught.pk)
        self.assertFalse(PersonaTraitDescriptor.objects.filter(persona=self.persona).exists())

    def test_known_learned_choice_is_offered_and_saved(self) -> None:
        """Regression for #5403."""
        learn_style(self.sheet, self.taught)
        self.assertCountEqual(self._offered(), [self.plain.pk, self.taught.pk])
        self._save(self.taught.pk)
        row = PersonaTraitDescriptor.objects.get(persona=self.persona)
        self.assertEqual(row.option_id, self.taught.pk)
