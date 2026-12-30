"""Character-name search on the resource admin changelists."""

from django.test import TestCase, tag
from django.urls import reverse
from evennia.accounts.models import AccountDB

from world.character_sheets.factories import CharacterSheetFactory
from world.magic.models import CharacterAnima, CharacterAura


class CharacterResourceAdminSearchTests(TestCase):
    @tag("regression")
    def test_search_matches_character_name_in_both_changelists(self):
        """Regression for #6117: both lists search the sheet's underlying character."""
        staff = AccountDB.objects.create_superuser("resourceadmin", "staff@example.com", "password")
        self.client.force_login(staff)
        matching_sheet = CharacterSheetFactory(character__db_key="Silver Finch")
        other_sheet = CharacterSheetFactory(character__db_key="Copper Wren")
        for model in (CharacterAnima, CharacterAura):
            matching, _ = model.objects.get_or_create(character=matching_sheet)
            model.objects.get_or_create(character=other_sheet)
            with self.subTest(model=model.__name__):
                url = reverse(f"admin:arxii_{model._meta.model_name}_changelist")
                response = self.client.get(url, {"q": "finch"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(list(response.context["cl"].result_list), [matching])
