"""A face reread in the same process shows a mask's current rows (#5403)."""

from django.test import TestCase, tag

from world.character_sheets.models import CharacterSheet
from world.forms.factories import (
    CharacterFormFactory,
    CharacterFormStateFactory,
    CharacterFormValueFactory,
    FormTraitFactory,
    FormTraitOptionFactory,
    PersonaTraitDescriptorFactory,
)
from world.forms.models import FormType, TraitType
from world.forms.services.appearance import presented_traits
from world.roster.factories import RosterEntryFactory
from world.scenes.factories import PersonaFactory


@tag("regression")
class MaskRereadTests(TestCase):
    """Regression for #5403. A mask was composed from rows cached on the persona."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = RosterEntryFactory().character_sheet
        cls.tail = FormTraitFactory(
            name="tail_type", display_name="Tail", trait_type=TraitType.FEATURE
        )
        cls.barbed = FormTraitOptionFactory(trait=cls.tail, name="barbed", display_name="Barbed")
        cls.fluffy = FormTraitOptionFactory(trait=cls.tail, name="fluffy", display_name="Fluffy")
        form = CharacterFormFactory(character=cls.sheet, form_type=FormType.TRUE)
        CharacterFormValueFactory(form=form, trait=cls.tail, option=cls.barbed)
        CharacterFormStateFactory(character=cls.sheet, active_form=form)
        cls.mask = PersonaFactory(character_sheet=cls.sheet, name="Mask", is_fake_name=True)
        cls.sheet.active_persona = cls.mask
        cls.sheet.save(update_fields=["active_persona"])

    def _shown_tail(self) -> str:
        sheet = CharacterSheet.objects.get(pk=self.sheet.pk)
        traits = {t.trait_display: t.display for t in presented_traits(sheet)}
        return traits.get("Tail", "")

    def test_a_row_added_or_removed_after_a_first_read_shows(self) -> None:
        """Regression for #5403."""
        assert self._shown_tail() == "Barbed"  # warms whatever the first read keeps

        row = PersonaTraitDescriptorFactory(
            persona=self.mask, trait=self.tail, option=self.fluffy, text=""
        )
        assert self._shown_tail() == "Fluffy"

        row.delete()
        assert self._shown_tail() == "Barbed"
