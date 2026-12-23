"""The Call on favor cards read the scene the invocation rolls in (#5373)."""

from django.test import TestCase, tag
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory, RoomProfileFactory
from web.api.test_helpers import ApiClientMixin
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.scenes.factories import SceneFactory
from world.scenes.models import SceneCheckModifier
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import ensure_level_ladder
from world.worship.factories import (
    DevotionConfigFactory,
    DevotionStandingFactory,
    WorshippedBeingFactory,
)


@tag("regression")
class InvocationCardSceneRegressionTests(ApiClientMixin, TestCase):
    def test_the_picker_card_lists_the_scene_surroundings(self) -> None:
        """Regression for #5373."""
        ensure_level_ladder()
        seed_check_resolution_tables()
        account = AccountFactory()
        room = RoomProfileFactory().objectdb
        sheet = CharacterSheetFactory()
        sheet.character.location = room
        entry = RosterEntryFactory(character_sheet=sheet)
        RosterTenureFactory(roster_entry=entry, player_data__account=account)
        check_type = CheckTypeFactory(name="<Invocation>")
        DevotionConfigFactory(invocation_check_type=check_type)
        being = WorshippedBeingFactory()
        DevotionStandingFactory(character_sheet=sheet, being=being, favor=10)
        scene = SceneFactory(location=room.room_profile, is_active=True, name="<Shrine>")
        SceneCheckModifier.objects.create(scene=scene, check_type=check_type, modifier_value=40)
        client = APIClient()
        client.force_authenticate(user=account)

        response = self.api_as(sheet.character).get("/api/worship/beings/invocation-options/")

        self.assertEqual(response.status_code, 200, response.content[:400])
        (option,) = response.json()["beings"]
        self.assertIn(
            "Scene surroundings: <Shrine>",
            [line["label"] for line in option["check_card"]["modifiers"]],
        )
