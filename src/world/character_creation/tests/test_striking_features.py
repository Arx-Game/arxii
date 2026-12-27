"""Striking features in character creation (#5283).

A draft's striking feature is a row: a quality on a form trait or on one of the draft's
markings. The first is free and each one after costs 1 CG point. A trait holding one may
take any option the trait carries, and finalize turns each row into the modifier itself.
"""

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase, tag
from evennia.accounts.models import AccountDB
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_creation.factories import CharacterDraftFactory
from world.character_creation.models import DraftStrikingFeature
from world.character_creation.offers import (
    drop_unavailable_form_picks,
    drop_unoffered_striking_features,
)
from world.character_creation.services import finalize_character
from world.character_creation.tests.finalization_fixtures import (
    DEFAULT_STATS,
    FinalizationTestMixin,
)
from world.character_creation.validators import _get_form_trait_errors
from world.forms.constants import StrikingQuality
from world.forms.factories import FormTraitFactory, FormTraitOptionFactory
from world.forms.models import PersonaTraitDescriptor, SpeciesFormTrait
from world.forms.services import get_cg_form_options
from world.forms.services.striking import striking_features
from world.forms.tests.test_striking import make_quality_targets
from world.mechanics.services import get_modifier_total
from world.species.models import Species

ROWS_URL = "/api/character-creation/draft-striking-features/"


def _species_with(*traits, name="Striking Test Species"):
    """A species that offers every option of each trait in creation."""
    species = Species.objects.create(name=name)
    for trait in traits:
        link = SpeciesFormTrait.objects.create(
            species=species, trait=trait, is_available_in_cg=True
        )
        link.allowed_options.set(trait.options.all())
    return species


class DraftStrikingFeatureModelTests(TestCase):
    """A row names exactly one feature, and a feature holds a quality once."""

    @classmethod
    def setUpTestData(cls):
        cls.draft = CharacterDraftFactory(account=AccountFactory())
        cls.eyes = FormTraitFactory(name="eye_color", display_name="Eye Color")
        cls.scar = cls.draft.markings.create(body_region="face", kind="scar", name="Burn")

    def test_a_row_with_no_feature_is_refused(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            DraftStrikingFeature.objects.create(draft=self.draft, quality=StrikingQuality.ALLURING)

    def test_a_row_with_two_features_is_refused(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            DraftStrikingFeature.objects.create(
                draft=self.draft,
                trait=self.eyes,
                marking=self.scar,
                quality=StrikingQuality.ALLURING,
            )

    def test_a_trait_holds_a_quality_once(self):
        DraftStrikingFeature.objects.create(
            draft=self.draft, trait=self.eyes, quality=StrikingQuality.ALLURING
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            DraftStrikingFeature.objects.create(
                draft=self.draft, trait=self.eyes, quality=StrikingQuality.ALLURING
            )

    def test_a_marking_holds_a_quality_once(self):
        DraftStrikingFeature.objects.create(
            draft=self.draft, marking=self.scar, quality=StrikingQuality.MENACING
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            DraftStrikingFeature.objects.create(
                draft=self.draft, marking=self.scar, quality=StrikingQuality.MENACING
            )

    def test_the_row_reads_the_features_own_name(self):
        on_trait = DraftStrikingFeature.objects.create(
            draft=self.draft, trait=self.eyes, quality=StrikingQuality.ALLURING
        )
        on_marking = DraftStrikingFeature.objects.create(
            draft=self.draft, marking=self.scar, quality=StrikingQuality.MENACING
        )
        assert on_trait.feature_name == "Eye Color"
        assert on_marking.feature_name == "Burn"


class StrikingFeatureCostTests(TestCase):
    """The first striking feature is free and each one after costs 1 CG point."""

    @classmethod
    def setUpTestData(cls):
        cls.eyes = FormTraitFactory(name="eye_color", display_name="Eye Color")
        cls.hair = FormTraitFactory(name="hair_color", display_name="Hair Color")

    def setUp(self):
        self.draft = CharacterDraftFactory(account=AccountFactory())

    def _add(self, trait, quality):
        return DraftStrikingFeature.objects.create(draft=self.draft, trait=trait, quality=quality)

    def _line(self):
        return [
            entry
            for entry in self.draft.calculate_cg_points_breakdown()
            if entry["category"] == "striking_feature"
        ]

    def test_each_row_after_the_first_costs_one(self):
        self._add(self.eyes, StrikingQuality.ALLURING)
        self._add(self.eyes, StrikingQuality.MENACING)
        self._add(self.hair, StrikingQuality.MAJESTIC)
        assert self.draft.striking_feature_cost() == 2
        assert self._line() == [
            {"category": "striking_feature", "item": "Striking features", "cost": 2}
        ]

    def test_removing_the_first_row_gives_one_point_back(self):
        first = self._add(self.eyes, StrikingQuality.ALLURING)
        self._add(self.eyes, StrikingQuality.MENACING)
        spent = self.draft.calculate_cg_points_spent()
        first.delete()
        assert self.draft.calculate_cg_points_spent() == spent - 1
        assert self.draft.striking_feature_cost() == 0


class StrikingFeatureApiTests(TestCase):
    """The draft's striking-feature endpoint and what the draft reports."""

    @classmethod
    def setUpTestData(cls):
        cls.targets = make_quality_targets()
        cls.user = AccountFactory(username="striking")
        cls.eyes = FormTraitFactory(name="eye_color", display_name="Eye Color")
        cls.grey = FormTraitOptionFactory(trait=cls.eyes, name="grey", display_name="Grey")
        cls.horns = FormTraitFactory(name="horn_shape", display_name="Horn Shape")
        FormTraitOptionFactory(trait=cls.horns, name="curled", display_name="Curled")
        cls.species = _species_with(cls.eyes)

    def setUp(self):
        self.draft = CharacterDraftFactory(
            account=self.user,
            selected_species=self.species,
            draft_data={"form_traits": {"eye_color": self.grey.id}},
        )
        self.scar = self.draft.markings.create(body_region="face", kind="scar", name="Burn")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _post(self, **body):
        return self.client.post(ROWS_URL, body, format="json")

    def _draft_payload(self):
        resp = self.client.get(f"/api/character-creation/drafts/{self.draft.id}/")
        assert resp.status_code == status.HTTP_200_OK
        return resp.data

    def test_the_draft_offers_the_three_qualities_with_nothing_authored(self):
        data = self._draft_payload()
        assert data["striking_qualities"] == [
            {"value": "allure", "label": "Alluring"},
            {"value": "menace", "label": "Menacing"},
            {"value": "majesty", "label": "Majestic"},
        ]
        assert data["striking_features"] == []

    def test_a_quality_with_no_target_is_not_offered_and_is_refused(self):
        self.targets["majesty"].delete()
        values = [q["value"] for q in self._draft_payload()["striking_qualities"]]
        assert values == ["allure", "menace"]
        resp = self._post(trait=self.eyes.id, quality="majesty")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "not available" in str(resp.data["quality"])

    def test_a_trait_with_no_option_chosen_is_refused(self):
        self.draft.draft_data["form_traits"] = {}
        self.draft.save()
        resp = self._post(trait=self.eyes.id, quality="allure")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "Pick your character's eye color" in str(resp.data["trait"])

    def test_a_trait_the_species_does_not_have_is_refused(self):
        resp = self._post(trait=self.horns.id, quality="allure")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "does not have that feature" in str(resp.data["trait"])

    def test_a_row_names_exactly_one_feature(self):
        neither = self._post(quality="allure")
        both = self._post(trait=self.eyes.id, marking=self.scar.id, quality="allure")
        assert neither.status_code == status.HTTP_400_BAD_REQUEST
        assert both.status_code == status.HTTP_400_BAD_REQUEST

    def test_another_drafts_marking_is_refused(self):
        other_user = get_user_model().objects.create_user(username="striking2", password="pw")
        other = CharacterDraftFactory(account=other_user)
        foreign = other.markings.create(body_region="face", kind="scar", name="Not mine")
        resp = self._post(marking=foreign.id, quality="menace")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        # It answers as a marking that does not exist does, so the id tells nothing.
        missing = self._post(marking=foreign.id + 9999, quality="menace")
        assert str(resp.data["marking"][0].code) == str(missing.data["marking"][0].code)
        assert self.draft.striking_features.count() == 0

    def test_a_marking_takes_a_row_and_a_patch_changes_its_quality(self):
        created = self._post(marking=self.scar.id, quality="menace")
        assert created.status_code == status.HTTP_201_CREATED
        assert created.data["marking"] == self.scar.id
        assert created.data["trait_name"] == ""
        patched = self.client.patch(
            f"{ROWS_URL}{created.data['id']}/", {"quality": "majesty"}, format="json"
        )
        assert patched.status_code == status.HTTP_200_OK
        row = self.draft.striking_features.get()
        assert (row.marking_id, row.trait_id, row.quality) == (self.scar.id, None, "majesty")

    def test_a_patch_moves_a_row_to_another_feature(self):
        created = self._post(marking=self.scar.id, quality="menace")
        patched = self.client.patch(
            f"{ROWS_URL}{created.data['id']}/", {"trait": self.eyes.id}, format="json"
        )
        assert patched.status_code == status.HTTP_200_OK
        row = self.draft.striking_features.get()
        assert (row.marking_id, row.trait_id, row.quality) == (None, self.eyes.id, "menace")

    def test_a_patch_onto_a_held_pair_is_refused(self):
        self._post(trait=self.eyes.id, quality="allure")
        second = self._post(trait=self.eyes.id, quality="menace")
        resp = self.client.patch(
            f"{ROWS_URL}{second.data['id']}/", {"quality": "allure"}, format="json"
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_another_accounts_rows_are_not_listed_or_reachable(self):
        mine = self._post(trait=self.eyes.id, quality="allure")
        stranger = get_user_model().objects.create_user(username="striking3", password="pw")
        client = APIClient()
        client.force_authenticate(user=stranger)
        assert client.get(ROWS_URL).data == []
        assert (
            client.delete(f"{ROWS_URL}{mine.data['id']}/").status_code == status.HTTP_404_NOT_FOUND
        )

    def test_an_account_with_no_draft_is_refused(self):
        stranger = get_user_model().objects.create_user(username="striking4", password="pw")
        client = APIClient()
        client.force_authenticate(user=stranger)
        resp = client.post(ROWS_URL, {"trait": self.eyes.id, "quality": "allure"}, format="json")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_a_new_species_drops_the_rows_on_traits_it_does_not_offer(self):
        self._post(trait=self.eyes.id, quality="allure")
        self._post(marking=self.scar.id, quality="menace")
        hornless = _species_with(self.horns, name="Horned Species")
        resp = self.client.patch(
            f"/api/character-creation/drafts/{self.draft.id}/",
            {"selected_species_id": hornless.id},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK, resp.data
        assert [row.marking_id for row in self.draft.striking_features.all()] == [self.scar.id]


class StrikingFeaturePaletteTests(TestCase):
    """A striking feature opens no colors on its trait (#5605, reversing ADR-0287's
    widened palette); a color the draft may no longer hold is cleared on save."""

    @classmethod
    def setUpTestData(cls):
        cls.account = AccountFactory()
        cls.trait = FormTraitFactory(name="hair_color", display_name="Hair Color")
        cls.allowed = FormTraitOptionFactory(trait=cls.trait, name="black", display_name="Black")
        cls.unnatural = FormTraitOptionFactory(
            trait=cls.trait, name="unnatural", display_name="Unnatural"
        )
        cls.trait.unnatural_option = cls.unnatural
        cls.trait.save(update_fields=["unnatural_option"])
        cls.other = FormTraitFactory(name="eye_color", display_name="Eye Color")
        FormTraitOptionFactory(trait=cls.other, name="grey", display_name="Grey")
        cls.species = Species.objects.create(name="Palette Test Species")
        link = SpeciesFormTrait.objects.create(
            species=cls.species, trait=cls.trait, is_available_in_cg=True
        )
        link.allowed_options.set([cls.allowed])
        SpeciesFormTrait.objects.create(
            species=cls.species, trait=cls.other, is_available_in_cg=True
        ).allowed_options.set(cls.other.options.all())

    def _draft(self, **data):
        return CharacterDraftFactory(
            account=self.account, selected_species=self.species, draft_data=data
        )

    def _row(self, draft, trait, quality=StrikingQuality.ALLURING):
        return DraftStrikingFeature.objects.create(draft=draft, trait=trait, quality=quality)

    def test_an_off_palette_option_is_an_error_with_no_striking_feature(self):
        draft = self._draft(form_traits={"hair_color": self.unnatural.id})
        assert any("not available" in e for e in _get_form_trait_errors(draft))

    def test_a_striking_feature_does_not_make_an_off_list_option_legal(self):
        draft = self._draft(form_traits={"hair_color": self.unnatural.id})
        self._row(draft, self.trait)
        assert any("not available" in e for e in _get_form_trait_errors(draft))

    def test_an_off_list_pick_is_cleared_and_a_listed_one_kept(self):
        grey = self.other.options.get()
        draft = self._draft(form_traits={"hair_color": self.unnatural.id, "eye_color": grey.id})
        self._row(draft, self.trait)
        drop_unavailable_form_picks(draft)
        draft.refresh_from_db()
        assert draft.draft_data["form_traits"] == {"eye_color": grey.id}
        # The striking feature stays, and now asks for a color again.
        left_over = "Pick your character's hair color, or remove the striking feature"
        assert left_over in _get_form_trait_errors(draft)

    def test_a_striking_feature_on_another_trait_opens_nothing_here(self):
        draft = self._draft(
            form_traits={"hair_color": self.unnatural.id, "eye_color": self.other.options.get().id}
        )
        self._row(draft, self.other)
        assert any("not available" in e for e in _get_form_trait_errors(draft))

    def test_a_row_left_on_a_trait_with_no_value_is_named(self):
        draft = self._draft(form_traits={})
        self._row(draft, self.trait)
        left_over = "Pick your character's hair color, or remove the striking feature"
        assert left_over in _get_form_trait_errors(draft)

    @tag("regression")
    def test_a_missing_required_feature_reads_right_in_the_plural(self):
        """Regression for #5962. The stage list said "Select a Ears"."""
        ears = FormTraitFactory(name="ears", display_name="Ears")
        SpeciesFormTrait.objects.create(
            species=self.species, trait=ears, is_available_in_cg=True, is_required=True
        )
        assert "Pick your character's ears" in _get_form_trait_errors(self._draft())

    def test_the_unnatural_option_is_never_in_the_cg_palette(self):
        palette = get_cg_form_options(self.species)
        assert [o.name for o in palette[self.trait]] == ["black"]

    def test_dropping_unoffered_rows_keeps_offered_ones(self):
        draft = self._draft(form_traits={"hair_color": self.allowed.id})
        self._row(draft, self.trait)
        drop_unoffered_striking_features(draft)
        assert draft.striking_features.count() == 1


class StrikingFeatureFinalizeTests(FinalizationTestMixin, TestCase):
    """From a row in the draft to the modifier a character carries."""

    def setUp(self):
        self._flush_common_caches()
        self.account = AccountDB.objects.create(username="strikingfinalize")
        self._setup_finalization_base(self, prefix="Striking Test", height_min=700, height_max=800)
        self.targets = make_quality_targets()
        self.eyes = FormTraitFactory(name="eye_color", display_name="Eye Color")
        self.grey = FormTraitOptionFactory(trait=self.eyes, name="grey", display_name="Grey")
        self.hair = FormTraitFactory(name="hair_color", display_name="Hair Color")
        self.black = FormTraitOptionFactory(trait=self.hair, name="black", display_name="Black")

    def _draft(self):
        draft = self._create_base_draft(first_name="Sable", stats=DEFAULT_STATS)
        draft.draft_data["form_traits"] = {
            "eye_color": self.grey.id,
            "hair_color": self.black.id,
        }
        draft.draft_data["form_trait_descriptors"] = {
            "eye_color": "grey as a winter sea",
            # No striking feature on hair, so this description is not written.
            "hair_color": "black as a crow",
        }
        draft.save()
        return draft

    def test_only_a_trait_with_a_striking_feature_keeps_its_description(self):
        draft = self._draft()
        DraftStrikingFeature.objects.create(
            draft=draft, trait=self.eyes, quality=StrikingQuality.ALLURING
        )

        sheet = finalize_character(draft, add_to_roster=True).sheet_data

        written = {
            row.trait.name: row.text
            for row in PersonaTraitDescriptor.objects.filter(persona=sheet.primary_persona)
        }
        assert written == {"eye_color": "grey as a winter sea"}

    def test_a_draft_with_no_row_gets_no_modifier(self):
        sheet = finalize_character(self._draft(), add_to_roster=True).sheet_data
        assert get_modifier_total(sheet, self.targets["allure"]) == 0
        assert striking_features(sheet) == []

    def test_a_quality_whose_target_has_gone_is_skipped(self):
        draft = self._draft()
        DraftStrikingFeature.objects.create(
            draft=draft, trait=self.eyes, quality=StrikingQuality.MAJESTIC
        )
        self.targets["majesty"].delete()

        sheet = finalize_character(draft, add_to_roster=True).sheet_data

        assert striking_features(sheet) == []
