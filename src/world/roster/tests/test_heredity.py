"""Tests for heredity stubs and the Parent Dominance service (#2815)."""

from django.db import IntegrityError, transaction
from django.test import TestCase

from world.character_sheets.factories import GenderFactory
from world.forms.factories import (
    FormTraitFactory,
    FormTraitOptionFactory,
    SpeciesFormTraitFactory,
)
from world.roster.constants import ParentageKind
from world.roster.factories import (
    KinspersonFactory,
    KinspersonTraitValueFactory,
    ParentageEdgeFactory,
)
from world.roster.services.heredity import (
    ParentLine,
    allowed_trait_options,
    derive_lines_for_child,
)
from world.species.factories import SpeciesFactory


class RitualInvokerConstraintTest(TestCase):
    """At most one ritual invoker per child."""

    def test_second_invoker_rejected(self):
        child = KinspersonFactory()
        ParentageEdgeFactory(
            child=child,
            kind=ParentageKind.TREE_OF_SOULS,
            is_ritual_invoker=True,
        )
        with transaction.atomic(), self.assertRaises(IntegrityError):
            ParentageEdgeFactory(
                child=child,
                kind=ParentageKind.TREE_OF_SOULS,
                is_ritual_invoker=True,
            )

    def test_multiple_non_invoker_edges_allowed(self):
        child = KinspersonFactory()
        ParentageEdgeFactory(child=child, kind=ParentageKind.TREE_OF_SOULS)
        ParentageEdgeFactory(child=child, kind=ParentageKind.TREE_OF_SOULS)
        self.assertEqual(child.parentage_up.count(), 2)


class DeriveLinesForChildTest(TestCase):
    """Role derivation is kind-aware: gender for BIOLOGICAL, invoker for Tree."""

    @classmethod
    def setUpTestData(cls):
        cls.female = GenderFactory(key="female", display_name="Female")
        cls.male = GenderFactory(key="male", display_name="Male")
        cls.khati = SpeciesFactory(name="Khati")
        cls.human = SpeciesFactory(name="Human")

    def test_biological_female_parent_is_dominant(self):
        child = KinspersonFactory()
        mother = KinspersonFactory(gender=self.female, species=self.khati)
        father = KinspersonFactory(gender=self.male, species=self.human)
        ParentageEdgeFactory(child=child, parent=mother)
        ParentageEdgeFactory(child=child, parent=father)
        lines = derive_lines_for_child(child)
        dominant = [line for line in lines if line.is_dominant_role]
        self.assertEqual(len(lines), 2)
        self.assertEqual(len(dominant), 1)
        self.assertEqual(dominant[0].kinsperson, mother)
        self.assertEqual(dominant[0].species, self.khati)

    def test_tree_invoker_is_dominant_regardless_of_gender(self):
        child = KinspersonFactory()
        invoker = KinspersonFactory(gender=self.male, species=self.khati)
        other = KinspersonFactory(gender=self.male, species=self.human)
        ParentageEdgeFactory(
            child=child,
            parent=invoker,
            kind=ParentageKind.TREE_OF_SOULS,
            is_ritual_invoker=True,
        )
        ParentageEdgeFactory(child=child, parent=other, kind=ParentageKind.TREE_OF_SOULS)
        lines = derive_lines_for_child(child)
        dominant = [line for line in lines if line.is_dominant_role]
        self.assertEqual(len(dominant), 1)
        self.assertEqual(dominant[0].kinsperson, invoker)


class AllowedTraitOptionsTest(TestCase):
    """A child's colors: the species list, plus every color a parent has recorded,
    plus a parent of another species' list on a trait that parent has nothing
    recorded on (#5605). A parent option the child already has is never repeated."""

    @classmethod
    def setUpTestData(cls):
        cls.khati = SpeciesFactory(name="Khati")
        cls.human = SpeciesFactory(name="Human")
        cls.hair = FormTraitFactory(name="hair_color")
        cls.black = FormTraitOptionFactory(trait=cls.hair, name="black")
        cls.brown = FormTraitOptionFactory(trait=cls.hair, name="brown")
        cls.red = FormTraitOptionFactory(trait=cls.hair, name="red")
        cls.blonde = FormTraitOptionFactory(trait=cls.hair, name="blonde")
        cls.silver = FormTraitOptionFactory(trait=cls.hair, name="silver")
        khati_hair = SpeciesFormTraitFactory(species=cls.khati, trait=cls.hair)
        khati_hair.allowed_options.set([cls.black, cls.brown])
        human_hair = SpeciesFormTraitFactory(species=cls.human, trait=cls.hair)
        human_hair.allowed_options.set([cls.black, cls.red, cls.blonde])

    def _lines(self, mother, father):
        return [
            ParentLine(
                kinsperson=mother,
                species=mother.species if mother else self.khati,
                band=None,
                is_dominant_role=True,
            ),
            ParentLine(
                kinsperson=father,
                species=father.species if father else None,
                band=None,
                is_dominant_role=False,
            ),
        ]

    def test_unrecorded_parent_of_another_species_offers_their_list(self):
        father = KinspersonFactory(species=self.human, name="Bob")
        allowed = allowed_trait_options(self.khati, self._lines(None, father))
        self.assertEqual(len(allowed.inherited), 1)
        entry = allowed.inherited[0]
        self.assertEqual(entry.trait, self.hair)
        self.assertEqual(set(entry.options), {self.red, self.blonde})
        self.assertEqual(entry.source, "Bob")
        self.assertEqual(entry.parent, father)
        self.assertFalse(entry.recorded)

    def test_recorded_parent_of_another_species_offers_only_their_color(self):
        father = KinspersonFactory(species=self.human, name="Bob")
        KinspersonTraitValueFactory(kinsperson=father, trait=self.hair, option=self.red)
        allowed = allowed_trait_options(self.khati, self._lines(None, father))
        self.assertEqual(len(allowed.inherited), 1)
        self.assertEqual(allowed.inherited[0].options, [self.red])
        self.assertTrue(allowed.inherited[0].recorded)

    def test_a_recorded_color_the_species_already_lists_adds_nothing(self):
        father = KinspersonFactory(species=self.human, name="Bob")
        KinspersonTraitValueFactory(kinsperson=father, trait=self.hair, option=self.black)
        allowed = allowed_trait_options(self.khati, self._lines(None, father))
        self.assertEqual(allowed.inherited, [])

    def test_same_species_parent_with_nothing_recorded_adds_nothing(self):
        mother = KinspersonFactory(species=self.khati)
        allowed = allowed_trait_options(self.khati, self._lines(mother, None)[:1])
        self.assertEqual(allowed.inherited, [])

    def test_same_species_parents_magical_color_passes_down(self):
        # A Khati father with silver hair, which no species lists, still passes it on.
        mother = KinspersonFactory(species=self.khati)
        father = KinspersonFactory(species=self.khati, name="Vash")
        KinspersonTraitValueFactory(kinsperson=father, trait=self.hair, option=self.silver)
        allowed = allowed_trait_options(self.khati, self._lines(mother, father))
        self.assertEqual(
            [(e.source, e.options) for e in allowed.inherited], [("Vash", [self.silver])]
        )

    def test_dominant_parents_recorded_color_passes_down(self):
        mother = KinspersonFactory(species=self.khati, name="Ilse")
        KinspersonTraitValueFactory(kinsperson=mother, trait=self.hair, option=self.silver)
        allowed = allowed_trait_options(self.khati, self._lines(mother, None)[:1])
        self.assertEqual(allowed.inherited[0].options, [self.silver])

    def test_two_recorded_parents_no_longer_narrow_the_species_list(self):
        mother = KinspersonFactory(species=self.khati)
        father = KinspersonFactory(species=self.khati)
        KinspersonTraitValueFactory(kinsperson=mother, trait=self.hair, option=self.brown)
        KinspersonTraitValueFactory(kinsperson=father, trait=self.hair, option=self.black)
        allowed = allowed_trait_options(self.khati, self._lines(mother, father))
        self.assertEqual(set(allowed.own[self.hair]), {self.black, self.brown})
        self.assertEqual(allowed.inherited, [])

    def test_invented_parent_of_another_species_offers_their_list(self):
        lines = [
            ParentLine(kinsperson=None, species=self.khati, band=None, is_dominant_role=True),
            ParentLine(kinsperson=None, species=self.human, band=None, is_dominant_role=False),
        ]
        allowed = allowed_trait_options(self.khati, lines)
        self.assertEqual(len(allowed.inherited), 1)
        self.assertEqual(set(allowed.inherited[0].options), {self.red, self.blonde})
        self.assertEqual(allowed.inherited[0].source, "Human parent")
        self.assertIsNone(allowed.inherited[0].parent)

    def test_a_color_two_parents_offer_is_listed_once(self):
        mother = KinspersonFactory(species=self.khati, name="Ilse")
        father = KinspersonFactory(species=self.khati, name="Vash")
        KinspersonTraitValueFactory(kinsperson=mother, trait=self.hair, option=self.silver)
        KinspersonTraitValueFactory(kinsperson=father, trait=self.hair, option=self.silver)
        allowed = allowed_trait_options(self.khati, self._lines(mother, father))
        self.assertEqual(
            [(e.source, e.options) for e in allowed.inherited], [("Ilse", [self.silver])]
        )

    def test_legal_option_ids_hold_the_species_list_and_the_parents_colors(self):
        father = KinspersonFactory(species=self.human)
        KinspersonTraitValueFactory(kinsperson=father, trait=self.hair, option=self.red)
        allowed = allowed_trait_options(self.khati, self._lines(None, father))
        self.assertEqual(
            allowed.legal_option_ids(),
            {self.hair.pk: {self.black.pk, self.brown.pk, self.red.pk}},
        )
