"""API tests for POST /api/agriculture/collect/ (#2237, #5288)."""

from django.test import tag
from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from world.agriculture.tests.test_action import _make_field
from world.character_sheets.factories import CharacterSheetFactory
from world.stories.tests.played_by import play_as

URL = "/api/agriculture/collect/"


class CollectFoodViewTests(APITestCase):
    @tag("regression")
    def test_collects_as_the_selected_character_not_another_of_the_account(self) -> None:
        """Regression for #5288. The account's selected character stands in the Field.

        The account's other character stands nowhere, so collecting as her finds no Field
        to harvest and refuses; collecting as the selected one lands the food.
        """
        field = _make_field(pool=50, name="ViewField")
        account = AccountFactory()
        selected = CharacterSheetFactory()
        other = CharacterSheetFactory()
        play_as(account, selected, select=True)
        play_as(account, other)
        selected.character.location = field.room_profile.objectdb
        selected.character.save()
        self.client.force_authenticate(user=account)

        response = self.client.post(URL, {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

    def test_no_selected_character_is_404(self) -> None:
        self.client.force_authenticate(user=AccountFactory())

        response = self.client.post(URL, {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
