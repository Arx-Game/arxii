"""The order the Appearance stage lists a species' features in."""

from django.test import TestCase, tag
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.forms.factories import FormTraitFactory
from world.forms.models import SpeciesFormTrait, TraitType
from world.species.models import Species


class FormOptionsTraitOrderTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.account = AccountFactory()
        cls.species = Species.objects.create(name="Trait Order Test Species")
        # Made in an order unlike the one the page should show, as production's rows
        # were: Eye Color first, and Hair Style sharing Hair Color's place.
        made = [
            ("eye_color", "Eye Color", 2),
            ("hair_style", "Hair Style", 1),
            ("hair_color", "Hair Color", 1),
        ]
        for name, display_name, sort_order in made:
            trait = FormTraitFactory(
                name=name,
                display_name=display_name,
                sort_order=sort_order,
                trait_type=TraitType.COLOR,
            )
            SpeciesFormTrait.objects.create(
                species=cls.species, trait=trait, is_available_in_cg=True
            )

    @tag("regression")
    def test_traits_come_in_their_own_order_then_by_name(self):
        """Regression for the Appearance stage listing Hair Style before Hair Color.

        The traits came out of an unordered query, so the page showed them in the order
        their rows were made.
        """
        client = APIClient()
        client.force_authenticate(user=self.account)
        resp = client.get(f"/api/character-creation/form-options/{self.species.id}/")
        assert resp.status_code == status.HTTP_200_OK
        names = [row["trait"]["display_name"] for row in resp.data["traits"]]
        assert names == ["Hair Color", "Hair Style", "Eye Color"]
