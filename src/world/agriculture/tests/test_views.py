"""API tests for POST /api/agriculture/collect/ (#2237, #5288)."""

from django.test import tag
from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory, RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.stories.tests.played_by import play_as

URL = "/api/agriculture/collect/"


def _make_field(*, pool: int, name: str = "Field"):
    """A Field RoomFeatureInstance with a crop and an uncollected pool."""
    from world.agriculture.models import CropType, FieldDetails
    from world.room_features.constants import (
        RoomFeatureInstallMechanism,
        RoomFeatureServiceStrategy,
    )
    from world.room_features.factories import RoomFeatureInstanceFactory
    from world.room_features.models import RoomFeatureKind

    kind = RoomFeatureKind.objects.create(
        name=name,
        max_level=5,
        service_strategy=RoomFeatureServiceStrategy.FIELD,
        install_mechanism=RoomFeatureInstallMechanism.PROJECT,
    )
    crop = CropType.objects.create(name=f"{name}Crop", base_production=10)
    instance = RoomFeatureInstanceFactory(feature_kind=kind)
    FieldDetails.objects.create(feature_instance=instance, crop_type=crop, uncollected_pool=pool)
    return instance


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

    @tag("regression")
    def test_a_field_is_collected_only_by_someone_standing_there(self) -> None:
        """Regression for #5692. A field is collected by a character in the field's room.

        The field keeps its food when the character is in another room or in none.
        """
        field = _make_field(pool=50, name="FarField")
        elsewhere = RoomProfileFactory().objectdb
        account = AccountFactory()
        sheet = CharacterSheetFactory()
        play_as(account, sheet, select=True)
        self.client.force_authenticate(user=account)

        for place in (elsewhere, None):
            sheet.character.location = place
            sheet.character.save()
            response = self.client.post(URL, {"field_instance_id": field.pk}, format="json")
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
            self.assertEqual(field.field_details.uncollected_pool, 50)

        sheet.character.location = field.room_profile.objectdb
        sheet.character.save()
        response = self.client.post(URL, {"field_instance_id": field.pk}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(field.field_details.uncollected_pool, 0)

    def test_no_selected_character_is_404(self) -> None:
        self.client.force_authenticate(user=AccountFactory())

        response = self.client.post(URL, {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
