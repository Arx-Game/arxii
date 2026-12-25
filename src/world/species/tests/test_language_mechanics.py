"""Tests for language mechanics (#2993): fluency bands, Language.trait link,
CG-finalize starting-language provisioning."""

from django.test import TestCase

from world.character_creation.factories import BeginningsFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.species.factories import SpeciesFactory
from world.species.language_constants import (
    FLUENT_GRANT_VALUE,
)
from world.species.models import Language
from world.species.services import provision_starting_languages
from world.traits.models import (
    CharacterTraitChange,
    CharacterTraitValue,
    Trait,
    TraitCategory,
    TraitType,
)


class ProvisionStartingLanguagesTest(TestCase):
    """Unit tests for provision_starting_languages (#2993)."""

    @classmethod
    def setUpTestData(cls) -> None:
        khatic_trait = Trait.objects.create(
            name="TestPSLKhatic",
            trait_type=TraitType.LANGUAGE,
            category=TraitCategory.GENERAL,
        )
        cls.khatic = Language.objects.create(name="TestPSLKhatic", trait=khatic_trait)
        cls.species = SpeciesFactory(name="TestPSLSpecies")
        cls.species.starting_languages.add(cls.khatic)

        arvani_trait = Trait.objects.create(
            name="TestPSLArvani",
            trait_type=TraitType.LANGUAGE,
            category=TraitCategory.GENERAL,
        )
        cls.arvani = Language.objects.create(
            name="TestPSLArvani", trait=arvani_trait, is_universal=True
        )

        cls.beginnings = BeginningsFactory()
        cls.sheet = CharacterSheetFactory(species=cls.species)

    def test_grants_universal_and_species_languages_at_fluent(self) -> None:
        granted = provision_starting_languages(self.sheet, beginnings=self.beginnings)
        values = {
            ctv.trait_id: ctv.value
            for ctv in CharacterTraitValue.objects.filter(character=self.sheet)
        }
        self.assertEqual(values[self.arvani.trait_id], FLUENT_GRANT_VALUE)
        self.assertEqual(values[self.khatic.trait_id], FLUENT_GRANT_VALUE)
        self.assertIn(self.arvani, granted)
        self.assertIn(self.khatic, granted)

    def test_misbegotten_flag_skips_species_language_but_keeps_universal(self) -> None:
        self.beginnings.grants_species_languages = False
        self.beginnings.save()
        provision_starting_languages(self.sheet, beginnings=self.beginnings)
        trait_ids = set(
            CharacterTraitValue.objects.filter(character=self.sheet).values_list(
                "trait_id", flat=True
            )
        )
        self.assertIn(self.arvani.trait_id, trait_ids)
        self.assertNotIn(self.khatic.trait_id, trait_ids)
        # Restore for other tests sharing setUpTestData's mutable beginnings row.
        self.beginnings.grants_species_languages = True
        self.beginnings.save()

    def test_idempotent_and_never_lowers(self) -> None:
        provision_starting_languages(self.sheet, beginnings=self.beginnings)
        ctv = CharacterTraitValue.objects.get(character=self.sheet, trait=self.arvani.trait)
        ctv.value = 90
        ctv.save()
        provision_starting_languages(self.sheet, beginnings=self.beginnings)
        ctv.refresh_from_db()
        self.assertEqual(ctv.value, 90)
        # Exactly one provenance row per language from CG.
        self.assertEqual(
            CharacterTraitChange.objects.filter(
                character_sheet=self.sheet, trait=self.arvani.trait
            ).count(),
            1,
        )

    def test_no_beginnings_still_grants_universal(self) -> None:
        granted = provision_starting_languages(self.sheet, beginnings=None)
        self.assertIn(self.arvani, granted)
        self.assertFalse(
            CharacterTraitValue.objects.filter(
                character=self.sheet, trait=self.khatic.trait
            ).exists()
        )
