from decimal import Decimal

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.forms.factories import (
    BuildFactory,
    CharacterFormFactory,
    CharacterFormStateFactory,
    FormTraitFactory,
    FormTraitOptionFactory,
    SpeciesFormTraitFactory,
)
from world.forms.models import FormType
from world.forms.services import calculate_weight, get_cg_form_options, revert_to_true_form
from world.species.factories import SpeciesFactory


class RevertToTrueFormTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()
        cls.character = cls.sheet.character

    def test_revert_sets_true_form_active(self):
        true_form = CharacterFormFactory(character=self.sheet, form_type=FormType.TRUE)
        alt_form = CharacterFormFactory(character=self.sheet, form_type=FormType.ALTERNATE)
        state = CharacterFormStateFactory(character=self.character.sheet_data, active_form=alt_form)

        revert_to_true_form(self.character)

        state.refresh_from_db()
        self.assertEqual(state.active_form, true_form)


class GetCGFormOptionsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.species = SpeciesFactory(name="Human")

        cls.hair_trait = FormTraitFactory(name="hair_color", display_name="Hair Color")
        cls.black = FormTraitOptionFactory(trait=cls.hair_trait, name="black", display_name="Black")
        cls.red = FormTraitOptionFactory(trait=cls.hair_trait, name="red", display_name="Red")
        cls.gray = FormTraitOptionFactory(trait=cls.hair_trait, name="gray", display_name="Gray")

        # Species has hair_color trait
        SpeciesFormTraitFactory(species=cls.species, trait=cls.hair_trait)

    def test_child_species_list_narrows_a_parent_that_lists_nothing(self):
        """A subspecies that lists its own options gets them, not its parent's
        empty list, which means every option (Sylv'alfar against Elf)."""
        parent = SpeciesFactory(name="TestParentOpen")
        child = SpeciesFactory(name="TestChildNarrow", parent=parent)
        # The child's row is made first, so a "last row wins" read lands on the parent's.
        child_row = SpeciesFormTraitFactory(species=child, trait=self.hair_trait)
        child_row.allowed_options.set([self.black])
        SpeciesFormTraitFactory(species=parent, trait=self.hair_trait)

        options = get_cg_form_options(child)

        self.assertEqual(options[self.hair_trait], [self.black])

    def test_child_species_with_an_empty_list_keeps_its_parents_list(self):
        """A subspecies row that lists nothing falls through to its parent's list
        instead of opening every option (Vulpi against Khati)."""
        parent = SpeciesFactory(name="TestParentNarrow")
        child = SpeciesFactory(name="TestChildOpen", parent=parent)
        parent_row = SpeciesFormTraitFactory(species=parent, trait=self.hair_trait)
        parent_row.allowed_options.set([self.red, self.gray])
        # Made after the parent's row, so a "last row wins" read lands on this empty one.
        SpeciesFormTraitFactory(species=child, trait=self.hair_trait)

        options = get_cg_form_options(child)

        self.assertCountEqual(options[self.hair_trait], [self.red, self.gray])


class CalculateWeightTest(TestCase):
    def test_weight_rounds_to_int(self):
        # 71 inches x 2.5 = 177.5 -> 177. No document says which way a half pound goes.
        athletic = BuildFactory(name="athletic", weight_factor=Decimal("2.5"))
        self.assertEqual(calculate_weight(71, athletic), 177)
