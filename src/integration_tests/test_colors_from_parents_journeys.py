"""Journey: a character's colors come from their species and their parents (#5605).

A Sireni draft is offered the Sireni hair colors. Naming a Human other parent adds the
Human colors the Sireni list lacks, under "Human parent", and a pick of one of them is
accepted. Taking the Human parent away clears that pick back to unselected, and the stage
asks for a hair color again. A striking feature on the hair opens nothing: a color no
species and no parent offers is cleared as soon as it is saved. The expected colors come
from the authored species lists and the maintainer's rule on the issue, not from the code
under test.
"""

from __future__ import annotations

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.character_creation.factories import CharacterDraftFactory
from world.forms.constants import StrikingQuality
from world.forms.factories import FormTraitFactory, FormTraitOptionFactory
from world.forms.models import SpeciesFormTrait
from world.forms.tests.test_striking import make_quality_targets
from world.species.factories import SpeciesFactory


class ColorsComeFromTheSpeciesAndTheParents(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.sireni = SpeciesFactory(name="Jc Sireni")
        self.human = SpeciesFactory(name="Jc Human")
        self.hair = FormTraitFactory(name="jc_hair_color", display_name="Hair color")
        self.teal = FormTraitOptionFactory(trait=self.hair, name="teal", display_name="Teal")
        self.black = FormTraitOptionFactory(trait=self.hair, name="black", display_name="Black")
        self.copper = FormTraitOptionFactory(trait=self.hair, name="copper", display_name="Copper")
        self.violet = FormTraitOptionFactory(trait=self.hair, name="violet", display_name="Violet")
        SpeciesFormTrait.objects.create(
            species=self.sireni, trait=self.hair, is_available_in_cg=True, is_required=True
        ).allowed_options.set([self.teal, self.black])
        SpeciesFormTrait.objects.create(
            species=self.human, trait=self.hair, is_available_in_cg=True
        ).allowed_options.set([self.black, self.copper])
        account = AccountFactory()
        self.draft = CharacterDraftFactory(account=account, selected_species=self.sireni)
        self.client = self.api(account)
        self.url = f"/api/character-creation/drafts/{self.draft.pk}/"

    def _options(self) -> dict:
        response = self.client.get(
            f"/api/character-creation/form-options/{self.sireni.pk}/", {"draft": self.draft.pk}
        )
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        (row,) = [row for row in body["traits"] if row["trait"]["id"] == self.hair.pk]
        return {
            "own": sorted(option["display_name"] for option in row["options"]),
            "parents": [
                (group["source"], sorted(option["display_name"] for option in group["options"]))
                for group in body["inherited"]
            ],
        }

    def _pick(self, option_id: int) -> dict:
        response = self.client.patch(
            self.url, {"draft_data": {"form_traits": {self.hair.name: option_id}}}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def _appearance_errors(self) -> list[str]:
        errors = self.client.get(self.url).json()["stage_errors"]
        return [message for messages in errors.values() for message in messages]

    def test_a_parents_color_is_offered_and_cleared_when_the_parent_goes(self) -> None:
        self.assertEqual(self._options(), {"own": ["Black", "Teal"], "parents": []})

        named = self.client.patch(
            self.url, {"second_parent_species_id": self.human.pk}, format="json"
        )
        self.assertEqual(named.status_code, 200, named.content)
        self.assertEqual(
            self._options(),
            {"own": ["Black", "Teal"], "parents": [("Jc Human parent", ["Copper"])]},
        )

        saved = self._pick(self.copper.pk)
        self.assertEqual(saved["draft_data"]["form_traits"], {self.hair.name: self.copper.pk})
        self.assertNotIn(
            "Hair color selection is not available to your species or lineage",
            self._appearance_errors(),
        )

        gone = self.client.patch(self.url, {"second_parent_species_id": None}, format="json")
        self.assertEqual(gone.status_code, 200, gone.content)
        self.assertEqual(gone.json()["draft_data"]["form_traits"], {})
        self.assertIn("Pick your character's hair color", self._appearance_errors())

    def test_a_striking_feature_opens_no_color(self) -> None:
        # The three modifier targets are what lets a quality be taken at all.
        make_quality_targets()
        self._pick(self.black.pk)
        row = self.client.post(
            "/api/character-creation/draft-striking-features/",
            {"trait": self.hair.pk, "quality": StrikingQuality.ALLURING},
            format="json",
        )
        self.assertEqual(row.status_code, 201, row.content)
        self.assertEqual(self._options()["own"], ["Black", "Teal"])

        saved = self._pick(self.violet.pk)
        self.assertEqual(saved["draft_data"]["form_traits"], {})
        self.assertIn(
            "Pick your character's hair color, or remove the striking feature",
            self._appearance_errors(),
        )
