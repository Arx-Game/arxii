"""The call preview asks for a GM or staff, as calling the check does (#5373)."""

from django.test import TestCase, tag
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.scenes.factories import InteractionFactory, SceneFactory, SceneParticipationFactory
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import ensure_level_ladder


@tag("regression")
class CallPreviewPermissionRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        seed_check_resolution_tables()
        cls.account = AccountFactory()
        cls.scene = SceneFactory()
        SceneParticipationFactory(scene=cls.scene, account=cls.account, is_gm=True)
        sheet = CharacterSheetFactory()
        InteractionFactory(scene=cls.scene, persona=sheet.primary_persona)
        cls.query = {
            "check_type": CheckTypeFactory().pk,
            "difficulty": "hard",
            "scene": cls.scene.pk,
            "targets": [sheet.pk],
        }

    def _preview(self):
        client = APIClient()
        client.force_authenticate(user=self.account)
        return client.get(reverse("checks:call-preview"), self.query)

    def test_a_scene_gm_with_no_gm_profile_is_refused(self) -> None:
        """Regression for #5373."""
        self.assertEqual(self._preview().status_code, status.HTTP_403_FORBIDDEN)

    def test_a_scene_gm_with_a_gm_profile_reads_the_preview(self) -> None:
        """Regression for #5373."""
        GMProfileFactory(account=self.account, level=GMLevel.JUNIOR)

        self.assertEqual(self._preview().status_code, status.HTTP_200_OK)
