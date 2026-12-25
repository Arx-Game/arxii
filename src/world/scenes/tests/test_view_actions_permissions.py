import json

from django.test import tag
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from core_management.test_utils import suppress_permission_errors
from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import (
    PersonaFactory,
    SceneFactory,
    SceneGMParticipationFactory,
    SceneOwnerParticipationFactory,
    SceneParticipationFactory,
)
from world.scenes.models import Scene


def _create_owned_persona(account, **persona_kwargs):
    """Create a Persona whose character is owned by the given account via RosterTenure."""
    identity = CharacterSheetFactory()
    player_data, _ = PlayerDataFactory._meta.model.objects.get_or_create(account=account)
    roster_entry = RosterEntryFactory(character_sheet__character=identity.character)
    RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)
    if persona_kwargs:
        return PersonaFactory(
            character_sheet=identity.character.sheet_data,
            **persona_kwargs,
        )
    return identity.primary_persona


class SceneViewActionsTestCase(APITestCase):
    """Test scene view actions and their associated permissions"""

    @classmethod
    def setUpTestData(cls):
        # Create accounts for different permission levels
        cls.owner_account = AccountFactory()
        cls.gm_account = AccountFactory()
        cls.participant_account = AccountFactory()
        cls.non_participant_account = AccountFactory()
        cls.staff_account = AccountFactory(is_staff=True)

        # Create scenes for different test scenarios
        cls.active_public_scene = SceneFactory(is_active=True)
        cls.active_private_scene = SceneFactory(
            is_active=True,
            privacy_mode=ScenePrivacyMode.PRIVATE,
        )
        cls.finished_scene = SceneFactory(is_active=False)
        cls.finished_scene.finish_scene()

        # Set up participations with different roles
        SceneOwnerParticipationFactory(
            scene=cls.active_public_scene,
            account=cls.owner_account,
        )
        SceneGMParticipationFactory(
            scene=cls.active_public_scene,
            account=cls.gm_account,
        )
        SceneParticipationFactory(
            scene=cls.active_public_scene,
            account=cls.participant_account,
        )

        # Set up private scene participations
        SceneOwnerParticipationFactory(
            scene=cls.active_private_scene,
            account=cls.owner_account,
        )
        SceneParticipationFactory(
            scene=cls.active_private_scene,
            account=cls.participant_account,
        )

        # Set up finished scene participations
        SceneOwnerParticipationFactory(
            scene=cls.finished_scene,
            account=cls.owner_account,
        )

    def test_finish_action_owner_permission(self):
        """Test scene owner can finish active scenes"""
        # Create a fresh scene to avoid reusing a finished one
        test_scene = SceneFactory(is_active=True)
        SceneOwnerParticipationFactory(scene=test_scene, account=self.owner_account)

        self.client.force_authenticate(user=self.owner_account)
        url = reverse("scene-finish", kwargs={"pk": test_scene.pk})
        response = self.client.post(url)

        assert response.status_code == status.HTTP_200_OK
        test_scene.refresh_from_db()
        assert not test_scene.is_active
        assert test_scene.date_finished is not None

    def test_finish_action_gm_permission(self):
        """Test scene GM can finish active scenes"""
        # Create a fresh scene for GM test
        test_scene = SceneFactory(is_active=True)
        SceneGMParticipationFactory(scene=test_scene, account=self.gm_account)

        self.client.force_authenticate(user=self.gm_account)
        url = reverse("scene-finish", kwargs={"pk": test_scene.pk})
        response = self.client.post(url)

        assert response.status_code == status.HTTP_200_OK

    def test_finish_action_staff_permission(self):
        """Test staff can finish any scene"""
        # Create a fresh scene for staff test
        test_scene = SceneFactory(is_active=True)

        self.client.force_authenticate(user=self.staff_account)
        url = reverse("scene-finish", kwargs={"pk": test_scene.pk})
        response = self.client.post(url)

        assert response.status_code == status.HTTP_200_OK

    @suppress_permission_errors
    def test_finish_action_participant_denied(self):
        """Test regular participant cannot finish scenes"""
        self.client.force_authenticate(user=self.participant_account)
        url = reverse("scene-finish", kwargs={"pk": self.active_public_scene.pk})
        response = self.client.post(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    @suppress_permission_errors
    def test_finish_action_non_participant_denied(self):
        """Test non-participant cannot finish scenes"""
        self.client.force_authenticate(user=self.non_participant_account)
        url = reverse("scene-finish", kwargs={"pk": self.active_public_scene.pk})
        response = self.client.post(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_finish_action_already_finished_scene(self):
        """Test finishing already finished scene returns error"""
        self.client.force_authenticate(user=self.owner_account)
        url = reverse("scene-finish", kwargs={"pk": self.finished_scene.pk})
        response = self.client.post(url)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "already finished" in response.data["error"]

    @tag("regression")
    @suppress_permission_errors
    def test_anonymous_finish_is_refused_not_a_server_error(self):
        """Regression for #5363. An anonymous POST to finish answered 500: the permission
        class asked the anonymous user for its scene participations."""
        url = reverse("scene-finish", kwargs={"pk": self.active_public_scene.pk})
        response = self.client.post(url)

        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

    @tag("regression")
    @suppress_permission_errors
    def test_anonymous_update_and_delete_are_refused_not_a_server_error(self):
        """Regression for #5363. Update and delete share finish's owner permission class."""
        url = reverse("scene-detail", kwargs={"pk": self.active_public_scene.pk})
        for response in (self.client.patch(url, {"name": "Mine"}), self.client.delete(url)):
            assert response.status_code in (
                status.HTTP_401_UNAUTHORIZED,
                status.HTTP_403_FORBIDDEN,
            )

    def test_scene_update_owner_permission(self):
        """Test scene owner can update scenes"""
        test_scene = SceneFactory(is_active=True)
        SceneOwnerParticipationFactory(scene=test_scene, account=self.owner_account)

        self.client.force_authenticate(user=self.owner_account)
        url = reverse("scene-detail", kwargs={"pk": test_scene.pk})
        data = {"name": "Updated Scene Name", "description": "New description"}
        response = self.client.patch(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_200_OK
        test_scene.refresh_from_db()
        assert test_scene.name == "Updated Scene Name"

    @suppress_permission_errors
    def test_scene_update_gm_denied(self):
        """Test scene GM cannot update scenes (only finish)"""
        self.client.force_authenticate(user=self.gm_account)
        url = reverse("scene-detail", kwargs={"pk": self.active_public_scene.pk})
        data = {"name": "Updated Scene Name"}
        response = self.client.patch(url, data)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    @suppress_permission_errors
    def test_scene_update_participant_denied(self):
        """Test regular participant cannot update scenes"""
        self.client.force_authenticate(user=self.participant_account)
        url = reverse("scene-detail", kwargs={"pk": self.active_public_scene.pk})
        data = {"name": "Updated Scene Name"}
        response = self.client.patch(url, data)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_scene_delete_owner_permission(self):
        """Test scene owner can delete scenes"""
        deletable_scene = SceneFactory()
        SceneOwnerParticipationFactory(
            scene=deletable_scene,
            account=self.owner_account,
        )

        self.client.force_authenticate(user=self.owner_account)
        url = reverse("scene-detail", kwargs={"pk": deletable_scene.pk})
        response = self.client.delete(url)

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not Scene.objects.filter(pk=deletable_scene.pk).exists()

    def test_scene_delete_staff_permission(self):
        """Test staff can delete any scene"""
        deletable_scene = SceneFactory()

        self.client.force_authenticate(user=self.staff_account)
        url = reverse("scene-detail", kwargs={"pk": deletable_scene.pk})
        response = self.client.delete(url)

        assert response.status_code == status.HTTP_204_NO_CONTENT

    def test_scene_retrieve_private_scene_participant_access(self):
        """Test participant can retrieve private scenes"""
        self.client.force_authenticate(user=self.participant_account)
        url = reverse("scene-detail", kwargs={"pk": self.active_private_scene.pk})
        response = self.client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert response.data["id"] == self.active_private_scene.id

    @suppress_permission_errors
    def test_scene_retrieve_private_scene_non_participant_denied(self):
        """Test non-participant cannot retrieve private scenes"""
        self.client.force_authenticate(user=self.non_participant_account)
        url = reverse("scene-detail", kwargs={"pk": self.active_private_scene.pk})
        response = self.client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_scene_retrieve_private_scene_staff_access(self):
        """Test staff can retrieve private scenes"""
        self.client.force_authenticate(user=self.staff_account)
        url = reverse("scene-detail", kwargs={"pk": self.active_private_scene.pk})
        response = self.client.get(url)

        assert response.status_code == status.HTTP_200_OK


class PersonaViewPermissionsTestCase(APITestCase):
    """Test persona view permissions based on character ownership"""

    @classmethod
    def setUpTestData(cls):
        cls.participant_account = AccountFactory()
        cls.non_participant_account = AccountFactory()
        cls.staff_account = AccountFactory(is_staff=True)

        cls.scene = SceneFactory()
        cls.participation = SceneParticipationFactory(
            scene=cls.scene,
            account=cls.participant_account,
        )
        cls.staff_participation = SceneParticipationFactory(
            scene=cls.scene,
            account=cls.staff_account,
        )
        cls.persona = _create_owned_persona(cls.participant_account)

    def test_persona_create_is_locked_down_for_owner(self):
        """Even a character owner — who passes the create permission — cannot POST a
        persona; the create endpoint is gone (#1127). Method-not-allowed."""
        identity = CharacterSheetFactory()
        player_data, _ = PlayerDataFactory._meta.model.objects.get_or_create(
            account=self.participant_account,
        )
        roster_entry = RosterEntryFactory(character_sheet__character=identity.character)
        RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)

        self.client.force_authenticate(user=self.participant_account)
        url = reverse("persona-list")
        data = {
            "character_sheet": identity.character.sheet_data.pk,
            "name": "New Persona",
            "description": "Test persona",
        }
        response = self.client.post(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

    @suppress_permission_errors
    def test_persona_create_non_participant_denied(self):
        """Test non-owner cannot create personas for characters they don't own"""
        self.client.force_authenticate(user=self.non_participant_account)
        url = reverse("persona-list")
        # Use a character owned by participant, not non_participant
        identity = CharacterSheetFactory()
        player_data, _ = PlayerDataFactory._meta.model.objects.get_or_create(
            account=self.participant_account,
        )
        roster_entry = RosterEntryFactory(character_sheet__character=identity.character)
        RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)

        data = {
            "character_sheet": identity.character.sheet_data.pk,
            "name": "New Persona",
            "description": "Test persona",
        }
        response = self.client.post(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_persona_create_is_locked_down_for_staff(self):
        """Even staff cannot POST a persona — the create endpoint is gone (#1127).
        Method-not-allowed."""
        self.client.force_authenticate(user=self.staff_account)
        url = reverse("persona-list")
        identity = CharacterSheetFactory()
        data = {
            "character_sheet": identity.character.sheet_data.pk,
            "name": "Staff Persona",
            "description": "Staff test persona",
        }
        response = self.client.post(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
