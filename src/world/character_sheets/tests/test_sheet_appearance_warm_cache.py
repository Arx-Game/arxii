"""A sheet reread in the same process shows a mask's current rows (#5403)."""

from django.test import tag
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from evennia_extensions.models import PlayerData
from world.forms.factories import (
    CharacterFormFactory,
    CharacterFormStateFactory,
    CharacterFormValueFactory,
    FormTraitFactory,
    FormTraitOptionFactory,
    PersonaTraitDescriptorFactory,
)
from world.forms.models import FormType, TraitType
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.scenes.factories import PersonaFactory


@tag("regression")
class MaskSheetRereadTests(APITestCase):
    """Regression for #5403. The sheet composed a mask from rows cached on the persona."""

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
        cls.stranger = AccountFactory()
        player_data, _ = PlayerData.objects.get_or_create(account=cls.stranger)
        RosterTenureFactory(player_data=player_data, roster_entry=RosterEntryFactory())

    def _shown_tail(self) -> str:
        self.client.force_authenticate(user=self.stranger)
        response = self.client.get(f"/api/character-sheets/{self.sheet.pk}/")
        traits = {t["trait"]: t["value"] for t in response.data["appearance"]["form_traits"]}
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
