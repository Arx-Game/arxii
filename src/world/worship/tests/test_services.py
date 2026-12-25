"""A conversion never touches the secret side of a declaration (#2361)."""

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.worship.factories import WorshippedBeingFactory
from world.worship.models import WorshipDeclaration
from world.worship.services import convert_public_worship


class ConvertPublicWorshipTests(TestCase):
    """#2361 — the single write path a conversion ceremony calls at finish."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.old_being = WorshippedBeingFactory()
        cls.new_being = WorshippedBeingFactory()
        cls.sheet = CharacterSheetFactory()

    def test_secret_side_of_declaration_untouched(self) -> None:
        """Ratified amendment #3 — convert_public_worship never writes secret fields."""
        from world.secrets.factories import SecretFactory

        dark_being = WorshippedBeingFactory()
        secret = SecretFactory(subject_sheet=self.sheet)
        declaration = WorshipDeclaration.objects.create(
            character_sheet=self.sheet,
            public_being=self.old_being,
            secret_being=dark_being,
            secret=secret,
        )
        convert_public_worship(self.sheet, self.new_being)
        declaration.refresh_from_db()
        self.assertEqual(declaration.secret_being_id, dark_being.pk)
        self.assertEqual(declaration.secret_id, secret.pk)
