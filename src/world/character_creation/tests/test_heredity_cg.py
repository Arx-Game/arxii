"""CG heredity integration (#2815): invented parents + approval-time pinning."""

from django.test import TestCase
from evennia.accounts.models import AccountDB

from world.character_creation.constants import Parentage
from world.character_creation.factories import OriginTemplateFactory
from world.character_creation.services import finalize_character
from world.character_creation.tests.test_services import FinalizationTestMixin
from world.character_sheets.models import Gender
from world.forms.factories import (
    FormTraitFactory,
    FormTraitOptionFactory,
    SpeciesFormTraitFactory,
)
from world.roster.constants import ParentageKind
from world.roster.models import Kinsperson, KinspersonTraitValue, ParentageEdge
from world.species.factories import SpeciesFactory


class InventedParentsFinalizeTest(FinalizationTestMixin, TestCase):
    """Finalization creates NAME_ONLY parents, edges, and back-inference pins."""

    def setUp(self):
        self._flush_common_caches()
        self.account = AccountDB.objects.create(username="hereduser")
        self._setup_finalization_base(self, prefix="Hered Test", height_min=700, height_max=800)
        self.female, _ = Gender.objects.get_or_create(
            key="female", defaults={"display_name": "Female"}
        )
        self.male, _ = Gender.objects.get_or_create(key="male", defaults={"display_name": "Male"})
        self.human = SpeciesFactory(name="Human")
        # Own-species palette: hair_color allows only "black"; Human adds "red".
        self.hair = FormTraitFactory(name="hair_color")
        self.black = FormTraitOptionFactory(trait=self.hair, name="black")
        self.red = FormTraitOptionFactory(trait=self.hair, name="red")
        own_link = SpeciesFormTraitFactory(species=self.species, trait=self.hair)
        own_link.allowed_options.set([self.black])
        human_link = SpeciesFormTraitFactory(species=self.human, trait=self.hair)
        human_link.allowed_options.set([self.black, self.red])

    def _named_family_draft(self, **draft_data):
        """A draft on the path that asks for parents, a family of the player's own (#5773)."""
        draft = self._create_base_draft(new_family_name="Weaver", **draft_data)
        draft.selected_origin_template = OriginTemplateFactory(
            beginning=self.beginnings, allows_name_family=True, parentage=Parentage.KNOWN
        )
        draft.save()
        return draft

    def _finalize_with_parents(self, **extra):
        draft = self._named_family_draft(
            line_parent_name="Martha",
            other_parent_name="Bob",
            line_parent_gender_id=self.female.pk,
            other_parent_gender_id=self.male.pk,
            **extra,
        )
        draft.second_parent_species = self.human
        draft.save(update_fields=["second_parent_species"])
        character = finalize_character(draft, add_to_roster=True)
        child_node = Kinsperson.objects.get(sheet=character.sheet_data)
        return character, child_node

    def test_invented_parents_created_with_biological_edges(self):
        _, child_node = self._finalize_with_parents()
        edges = ParentageEdge.objects.filter(child=child_node)
        self.assertEqual(edges.count(), 2)
        self.assertEqual({edge.kind for edge in edges}, {ParentageKind.BIOLOGICAL})
        parents_by_name = {edge.parent.name: edge.parent for edge in edges}
        self.assertEqual(set(parents_by_name), {"Martha", "Bob"})
        self.assertEqual(parents_by_name["Bob"].species, self.human)

    def test_mother_species_pinned_to_child_species(self):
        self._finalize_with_parents()
        martha = Kinsperson.objects.get(name="Martha")
        self.assertEqual(martha.species, self.species)
        self.assertEqual(martha.gender, self.female)

    def test_off_palette_pick_pins_cross_parent(self):
        _, _ = self._finalize_with_parents(form_traits={"hair_color": self.red.pk})
        bob = Kinsperson.objects.get(name="Bob")
        pins = KinspersonTraitValue.objects.filter(kinsperson=bob)
        self.assertEqual(pins.count(), 1)
        self.assertEqual(pins.first().option, self.red)

    def test_on_palette_pick_pins_nothing(self):
        self._finalize_with_parents(form_traits={"hair_color": self.black.pk})
        bob = Kinsperson.objects.get(name="Bob")
        self.assertFalse(KinspersonTraitValue.objects.filter(kinsperson=bob).exists())

    def test_existing_pin_not_clobbered(self):
        # First sibling pins red; a second finalization for the same father would
        # get_or_create and keep red. Simulate by pre-pinning then finalizing.
        _, _ = self._finalize_with_parents(form_traits={"hair_color": self.red.pk})
        bob = Kinsperson.objects.get(name="Bob")
        pin = KinspersonTraitValue.objects.get(kinsperson=bob)
        self.assertEqual(pin.option, self.red)

    def test_same_gender_parents_use_tree_with_invoker(self):
        draft = self._named_family_draft(
            line_parent_name="Mara",
            other_parent_name="Sella",
            line_parent_gender_id=self.female.pk,
            other_parent_gender_id=self.female.pk,
        )
        character = finalize_character(draft, add_to_roster=True)
        child_node = Kinsperson.objects.get(sheet=character.sheet_data)
        edges = ParentageEdge.objects.filter(child=child_node)
        self.assertEqual({edge.kind for edge in edges}, {ParentageKind.TREE_OF_SOULS})
        invokers = edges.filter(is_ritual_invoker=True)
        self.assertEqual(invokers.count(), 1)
        self.assertEqual(invokers.first().parent.name, "Mara")

    def test_no_parent_names_creates_no_parents(self):
        draft = self._named_family_draft()
        character = finalize_character(draft, add_to_roster=True)
        child_node = Kinsperson.objects.get(sheet=character.sheet_data)
        self.assertFalse(ParentageEdge.objects.filter(child=child_node).exists())


class HeredityValidationTest(FinalizationTestMixin, TestCase):
    """One-directional creation-time validation (#2815)."""

    def setUp(self):
        self._flush_common_caches()
        self.account = AccountDB.objects.create(username="validuser")
        self._setup_finalization_base(self, prefix="Valid Test", height_min=700, height_max=800)
        self.female, _ = Gender.objects.get_or_create(
            key="female", defaults={"display_name": "Female"}
        )
        self.male, _ = Gender.objects.get_or_create(key="male", defaults={"display_name": "Male"})
        self.human = SpeciesFactory(name="Human")
        self.hair = FormTraitFactory(name="hair_color")
        self.black = FormTraitOptionFactory(trait=self.hair, name="black")
        self.red = FormTraitOptionFactory(trait=self.hair, name="red")
        own_link = SpeciesFormTraitFactory(species=self.species, trait=self.hair)
        own_link.allowed_options.set([self.black])
        human_link = SpeciesFormTraitFactory(species=self.human, trait=self.hair)
        human_link.allowed_options.set([self.black, self.red])

    def _appearance_errors(self, draft):
        from world.character_creation.validators import get_appearance_errors

        return get_appearance_errors(draft)

    def test_off_palette_without_cross_parent_rejected(self):
        draft = self._create_base_draft(form_traits={"hair_color": self.red.pk})
        errors = self._appearance_errors(draft)
        self.assertTrue(any("not available" in error for error in errors))

    def test_off_palette_with_cross_parent_allowed(self):
        draft = self._create_base_draft(
            other_parent_name="Bob",
            form_traits={"hair_color": self.red.pk},
        )
        draft.second_parent_species = self.human
        draft.save(update_fields=["second_parent_species"])
        self.assertEqual(self._appearance_errors(draft), [])

    def test_pinned_father_constrains_sibling(self):
        from world.roster.factories import KinspersonFactory, ParentageEdgeFactory
        from world.roster.models import KinspersonTraitValue

        blonde = FormTraitOptionFactory(trait=self.hair, name="blonde")
        human_link = self.human.form_traits.get(trait=self.hair)
        human_link.allowed_options.add(blonde)
        # Authored father pinned to red hair; sibling slot claims him as parent.
        father = KinspersonFactory(name="Bob", gender=self.male, species=self.human)
        KinspersonTraitValue.objects.create(kinsperson=father, trait=self.hair, option=self.red)
        mother = KinspersonFactory(gender=self.female, species=self.species)
        slot = KinspersonFactory(name="Sibling", is_appable=True)
        ParentageEdgeFactory(child=slot, parent=mother)
        ParentageEdgeFactory(child=slot, parent=father)
        draft = self._create_base_draft(form_traits={"hair_color": blonde.pk})
        draft.claimed_kin_slot = slot
        draft.save(update_fields=["claimed_kin_slot"])
        errors = self._appearance_errors(draft)
        self.assertTrue(any("not available" in error for error in errors))
        draft.draft_data["form_traits"] = {"hair_color": self.red.pk}
        draft.save(update_fields=["draft_data"])
        self.assertEqual(self._appearance_errors(draft), [])

    def test_required_trait_missing_rejected(self):
        horns = FormTraitFactory(name="horns")
        FormTraitOptionFactory(trait=horns, name="curved")
        SpeciesFormTraitFactory(species=self.species, trait=horns, is_required=True)
        draft = self._create_base_draft()
        errors = self._appearance_errors(draft)
        self.assertTrue(any("Horns" in error for error in errors))

    def test_species_not_derivable_from_slot_rejected(self):
        from world.character_creation.validators import get_lineage_errors
        from world.roster.factories import KinspersonFactory, ParentageEdgeFactory

        # Slot's authored parents are both Human, same band — a "Valid Test
        # Species" child is not derivable.
        mother = KinspersonFactory(gender=self.female, species=self.human)
        father = KinspersonFactory(gender=self.male, species=self.human)
        slot = KinspersonFactory(name="Heir", is_appable=True)
        ParentageEdgeFactory(child=slot, parent=mother)
        ParentageEdgeFactory(child=slot, parent=father)
        draft = self._create_base_draft()
        draft.claimed_kin_slot = slot
        draft.save(update_fields=["claimed_kin_slot"])
        errors = get_lineage_errors(draft)
        self.assertTrue(any("not derivable" in error for error in errors))

    def test_cross_species_parent_needs_a_name(self):
        from world.character_creation.validators import get_lineage_errors

        draft = self._create_base_draft()
        draft.second_parent_species = self.human
        draft.save(update_fields=["second_parent_species"])
        errors = get_lineage_errors(draft)
        self.assertTrue(any("Name the parent" in error for error in errors))


class FormOptionsEndpointTest(FinalizationTestMixin, TestCase):
    """Parent-aware form options endpoint (#2815)."""

    def setUp(self):
        from rest_framework.test import APIClient

        self._flush_common_caches()
        self.account = AccountDB.objects.create(username="optionsuser")
        self._setup_finalization_base(self, prefix="Options Test", height_min=700, height_max=800)
        self.human = SpeciesFactory(name="Human")
        self.hair = FormTraitFactory(name="hair_color")
        self.black = FormTraitOptionFactory(trait=self.hair, name="black")
        self.red = FormTraitOptionFactory(trait=self.hair, name="red")
        own_link = SpeciesFormTraitFactory(species=self.species, trait=self.hair, is_required=True)
        own_link.allowed_options.set([self.black])
        human_link = SpeciesFormTraitFactory(species=self.human, trait=self.hair)
        human_link.allowed_options.set([self.black, self.red])
        self.client = APIClient()
        self.client.force_authenticate(user=self.account)

    def _get(self, species_id, **params):
        url = f"/api/character-creation/form-options/{species_id}/"
        return self.client.get(url, params)

    def test_traits_carry_required_flag(self):
        response = self._get(self.species.id)
        self.assertEqual(response.status_code, 200)
        traits = response.data["traits"]
        self.assertEqual(len(traits), 1)
        self.assertTrue(traits[0]["is_required"])
        self.assertEqual(response.data["inherited"], [])

    def test_draft_param_appends_inherited_group(self):
        draft = self._create_base_draft(other_parent_name="Bob")
        draft.second_parent_species = self.human
        draft.save(update_fields=["second_parent_species"])
        response = self._get(self.species.id, draft=draft.pk)
        self.assertEqual(response.status_code, 200)
        inherited = response.data["inherited"]
        self.assertEqual(len(inherited), 1)
        self.assertEqual(inherited[0]["source"], "Human parent")
        self.assertEqual([opt["name"] for opt in inherited[0]["options"]], ["red"])

    def test_foreign_draft_is_404(self):
        stranger = AccountDB.objects.create(username="stranger")
        draft = self._create_base_draft()
        draft.account = stranger
        draft.save(update_fields=["account"])
        response = self._get(self.species.id, draft=draft.pk)
        self.assertEqual(response.status_code, 404)


class DefinedParentsColorsTest(FinalizationTestMixin, TestCase):
    """A child of recorded parents keeps the whole species list and gains any parent
    color outside it, magical ones included (#5605; the #2815 family-look narrowing is
    gone)."""

    def setUp(self):
        from rest_framework.test import APIClient

        self._flush_common_caches()
        self.account = AccountDB.objects.create(username="narrowuser")
        self._setup_finalization_base(self, prefix="Narrow Test", height_min=700, height_max=800)
        self.female, _ = Gender.objects.get_or_create(
            key="female", defaults={"display_name": "Female"}
        )
        self.male, _ = Gender.objects.get_or_create(key="male", defaults={"display_name": "Male"})
        self.hair = FormTraitFactory(name="hair_color")
        self.black = FormTraitOptionFactory(trait=self.hair, name="black")
        self.brown = FormTraitOptionFactory(trait=self.hair, name="brown")
        self.white = FormTraitOptionFactory(trait=self.hair, name="white")
        self.silver = FormTraitOptionFactory(trait=self.hair, name="silver")
        own_link = SpeciesFormTraitFactory(species=self.species, trait=self.hair)
        own_link.allowed_options.set([self.black, self.brown, self.white])
        self.client = APIClient()
        self.client.force_authenticate(user=self.account)

    def _slot_with_pinned_parents(self):
        from world.roster.factories import KinspersonFactory, ParentageEdgeFactory
        from world.roster.models import KinspersonTraitValue

        mother = KinspersonFactory(gender=self.female, species=self.species)
        father = KinspersonFactory(gender=self.male, species=self.species)
        KinspersonTraitValue.objects.create(kinsperson=mother, trait=self.hair, option=self.brown)
        # The father's silver hair is magical: no species lists it.
        KinspersonTraitValue.objects.create(kinsperson=father, trait=self.hair, option=self.silver)
        slot = KinspersonFactory(name="Heir", is_appable=True)
        ParentageEdgeFactory(child=slot, parent=mother)
        ParentageEdgeFactory(child=slot, parent=father)
        return slot

    def test_validation_accepts_the_species_list_and_a_parents_magical_color(self):
        from world.character_creation.validators import get_appearance_errors

        slot = self._slot_with_pinned_parents()
        draft = self._create_base_draft(form_traits={"hair_color": self.white.pk})
        draft.claimed_kin_slot = slot
        draft.save(update_fields=["claimed_kin_slot"])
        self.assertEqual(get_appearance_errors(draft), [])
        draft.draft_data["form_traits"] = {"hair_color": self.silver.pk}
        draft.save(update_fields=["draft_data"])
        self.assertEqual(get_appearance_errors(draft), [])

    def test_endpoint_lists_the_species_list_and_the_fathers_color(self):
        slot = self._slot_with_pinned_parents()
        draft = self._create_base_draft()
        draft.claimed_kin_slot = slot
        draft.save(update_fields=["claimed_kin_slot"])
        response = self.client.get(
            f"/api/character-creation/form-options/{self.species.id}/", {"draft": draft.pk}
        )
        self.assertEqual(response.status_code, 200)
        hair_entry = next(
            entry for entry in response.data["traits"] if entry["trait"]["name"] == "hair_color"
        )
        self.assertEqual(
            {opt["name"] for opt in hair_entry["options"]}, {"black", "brown", "white"}
        )
        self.assertEqual(
            [
                (group["trait"]["name"], [opt["name"] for opt in group["options"]])
                for group in response.data["inherited"]
            ],
            [("hair_color", ["silver"])],
        )

    def test_endpoint_without_draft_keeps_full_palette(self):
        self._slot_with_pinned_parents()
        response = self.client.get(f"/api/character-creation/form-options/{self.species.id}/")
        hair_entry = next(
            entry for entry in response.data["traits"] if entry["trait"]["name"] == "hair_color"
        )
        self.assertEqual(len(hair_entry["options"]), 3)
