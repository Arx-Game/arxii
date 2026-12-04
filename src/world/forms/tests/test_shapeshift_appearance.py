"""A shapeshifted or temporarily changed character shows the changed body (#5403, call 79).

It uses only surfaces that existed before the fix, so it can be run against the unfixed code.
"""

from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.forms.factories import (
    CharacterFormFactory,
    CharacterFormStateFactory,
    CharacterFormValueFactory,
    FormTraitFactory,
    FormTraitOptionFactory,
    TemporaryFormChangeFactory,
)
from world.forms.models import FormType
from world.forms.services import get_presented_appearance, switch_form


@tag("regression")
class ChangedBodyShowsTests(TestCase):
    """Regression for #5403. The shown traits were read from the true form alone."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.hair = FormTraitFactory(name="hair_color", display_name="Hair Color")
        cls.black = FormTraitOptionFactory(trait=cls.hair, name="black", display_name="Black")
        cls.white = FormTraitOptionFactory(trait=cls.hair, name="white", display_name="White")

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character
        true_form = CharacterFormFactory(character=self.sheet, form_type=FormType.TRUE)
        CharacterFormValueFactory(form=true_form, trait=self.hair, option=self.black)
        CharacterFormStateFactory(character=self.sheet, active_form=true_form)

    def _shown_hair(self) -> str:
        shown = {t.trait_name: t.display for t in get_presented_appearance(self.character)}
        return shown.get("hair_color", "")

    def test_a_shapeshifted_character_shows_the_changed_body(self) -> None:
        """Regression for #5403."""
        shape = CharacterFormFactory(character=self.sheet, form_type=FormType.ALTERNATE)
        CharacterFormValueFactory(form=shape, trait=self.hair, option=self.white)

        switch_form(self.character, shape)

        assert self._shown_hair() == "White"

    def test_a_form_silent_about_a_trait_shows_the_true_value(self) -> None:
        """Regression for #5403."""
        battle = CharacterFormFactory(character=self.sheet, form_type=FormType.ALTERNATE)

        switch_form(self.character, battle)

        assert self._shown_hair() == "Black"

    def test_a_temporary_change_shows(self) -> None:
        """Regression for #5403."""
        TemporaryFormChangeFactory(character=self.sheet, trait=self.hair, option=self.white)

        assert self._shown_hair() == "White"
