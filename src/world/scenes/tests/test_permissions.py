from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from core_management.test_utils import suppress_permission_errors
from evennia_extensions.factories import AccountFactory, CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import (
    PersonaFactory,
    SceneFactory,
    SceneGMParticipationFactory,
    SceneOwnerParticipationFactory,
    SceneParticipationFactory,
)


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


class ScenePermissionsTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        # Create test accounts - expensive Evennia account creation happens once
        cls.owner = AccountFactory(username="owner")
        cls.gm = AccountFactory(username="gm")
        cls.participant = AccountFactory(username="participant")
        cls.outsider = AccountFactory(username="outsider")
        cls.staff = AccountFactory(username="staff", is_staff=True)

        # Create scene with different participation levels
        cls.scene = SceneFactory()
        SceneOwnerParticipationFactory(scene=cls.scene, account=cls.owner)
        SceneGMParticipationFactory(scene=cls.scene, account=cls.gm)
        SceneParticipationFactory(scene=cls.scene, account=cls.participant)

    def test_scene_list_public_access(self):
        """Anyone can list public scenes"""
        # Unauthenticated user
        url = reverse("scene-list")
        response = self.client.get(url)
        assert response.status_code == status.HTTP_200_OK

    def test_scene_detail_public_access(self):
        """Anyone can view public scene details"""
        url = reverse("scene-detail", kwargs={"pk": self.scene.pk})
        response = self.client.get(url)
        assert response.status_code == status.HTTP_200_OK

    @suppress_permission_errors
    def test_scene_detail_private_access(self):
        """Only participants can view private scenes"""
        private_scene = SceneFactory(privacy_mode=ScenePrivacyMode.PRIVATE)
        SceneParticipationFactory(scene=private_scene, account=self.participant)

        url = reverse("scene-detail", kwargs={"pk": private_scene.pk})

        # Outsider cannot access
        self.client.force_authenticate(user=self.outsider)
        response = self.client.get(url)
        assert response.status_code == status.HTTP_403_FORBIDDEN

        # Participant can access
        self.client.force_authenticate(user=self.participant)
        response = self.client.get(url)
        assert response.status_code == status.HTTP_200_OK

    @suppress_permission_errors
    def test_scene_modify_owner_permission(self):
        """Only scene owners can modify scenes"""
        url = reverse("scene-detail", kwargs={"pk": self.scene.pk})
        data = {"name": "Updated Scene Name"}

        # Outsider cannot modify
        self.client.force_authenticate(user=self.outsider)
        response = self.client.patch(url, data, format="json")
        assert response.status_code == status.HTTP_403_FORBIDDEN

        # Participant cannot modify
        self.client.force_authenticate(user=self.participant)
        response = self.client.patch(url, data, format="json")
        assert response.status_code == status.HTTP_403_FORBIDDEN

        # GM cannot modify (only finish)
        self.client.force_authenticate(user=self.gm)
        response = self.client.patch(url, data, format="json")
        assert response.status_code == status.HTTP_403_FORBIDDEN

        # Owner can modify
        self.client.force_authenticate(user=self.owner)
        response = self.client.patch(url, data, format="json")
        assert response.status_code == status.HTTP_200_OK

    def test_scene_modify_staff_permission(self):
        """Staff can always modify scenes"""
        url = reverse("scene-detail", kwargs={"pk": self.scene.pk})
        data = {"name": "Staff Updated Scene"}

        self.client.force_authenticate(user=self.staff)
        response = self.client.patch(url, data, format="json")
        assert response.status_code == status.HTTP_200_OK

    @suppress_permission_errors
    def test_scene_finish_permission(self):
        """Scene owners and staff can finish scenes"""
        url = reverse("scene-finish", kwargs={"pk": self.scene.pk})

        # Outsider cannot finish
        self.client.force_authenticate(user=self.outsider)
        response = self.client.post(url)
        assert response.status_code == status.HTTP_403_FORBIDDEN

        # Participant cannot finish
        self.client.force_authenticate(user=self.participant)
        response = self.client.post(url)
        assert response.status_code == status.HTTP_403_FORBIDDEN

        # Owner can finish
        self.client.force_authenticate(user=self.owner)
        response = self.client.post(url)
        assert response.status_code == status.HTTP_200_OK

    @suppress_permission_errors
    def test_scene_delete_permission(self):
        """Only staff can delete a scene, not its owner (#5695)."""
        scene_to_delete = SceneFactory()
        SceneOwnerParticipationFactory(scene=scene_to_delete, account=self.owner)

        url = reverse("scene-detail", kwargs={"pk": scene_to_delete.pk})

        # Outsider cannot delete
        self.client.force_authenticate(user=self.outsider)
        response = self.client.delete(url)
        assert response.status_code == status.HTTP_403_FORBIDDEN

        # Owner cannot delete
        self.client.force_authenticate(user=self.owner)
        response = self.client.delete(url)
        assert response.status_code == status.HTTP_403_FORBIDDEN


class PersonaPermissionsTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.participant = AccountFactory(username="participant")
        cls.outsider = AccountFactory(username="outsider")
        cls.staff = AccountFactory(username="staff", is_staff=True)

        cls.scene = SceneFactory()
        cls.participation = SceneParticipationFactory(
            scene=cls.scene,
            account=cls.participant,
        )
        cls.persona = _create_owned_persona(cls.participant)

    def test_persona_create_is_locked_down(self):
        """The raw create surface is gone (#1127). Even staff — who pass the create
        permission — get method-not-allowed, proving the endpoint itself is removed, not
        merely permission-gated. Personas come from the system / future designed IC flows."""
        identity = CharacterSheetFactory()
        url = reverse("persona-list")
        data = {"name": "Test Persona", "character_sheet": identity.character.sheet_data.pk}

        self.client.force_authenticate(user=self.staff)
        response = self.client.post(url, data, format="json")
        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

    def test_persona_update_and_delete_are_locked_down(self):
        """No raw update/destroy either — persona management goes through designed flows,
        not the REST surface. Method-not-allowed for owner and staff alike."""
        url = reverse("persona-detail", kwargs={"pk": self.persona.pk})

        self.client.force_authenticate(user=self.participant)
        assert (
            self.client.patch(url, {"name": "x"}, format="json").status_code
            == status.HTTP_405_METHOD_NOT_ALLOWED
        )
        assert self.client.delete(url).status_code == status.HTTP_405_METHOD_NOT_ALLOWED

        self.client.force_authenticate(user=self.staff)
        assert (
            self.client.patch(url, {"name": "x"}, format="json").status_code
            == status.HTTP_405_METHOD_NOT_ALLOWED
        )


def _place_account_in_a_room(account):
    """Give ``account`` an actively-tenured character standing in a fresh room.

    #3069 — scene creation now dispatches ``StartSceneAction``, which needs a
    real actor, so permission tests need a tenured character in a room, not
    a bare account.
    """
    room = ObjectDBFactory(db_typeclass_path="typeclasses.rooms.Room")
    char = CharacterFactory(location=room)
    sheet = CharacterSheetFactory(character=char)
    player_data, _ = PlayerDataFactory._meta.model.objects.get_or_create(account=account)
    roster_entry = RosterEntryFactory(character_sheet=sheet)
    RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)
    set_selected_entry(player_data, roster_entry)
    return room


class SceneCreationPermissionsTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = AccountFactory(username="user")
        cls.staff = AccountFactory(username="staff", is_staff=True)
        cls.user_room = _place_account_in_a_room(cls.user)
        cls.staff_room = _place_account_in_a_room(cls.staff)

    @suppress_permission_errors
    def test_scene_creation_authenticated_only(self):
        """Only authenticated users can create scenes"""
        url = reverse("scene-list")

        # Unauthenticated cannot create
        response = self.client.post(url, {"location_id": self.user_room.id}, format="json")
        assert response.status_code == status.HTTP_403_FORBIDDEN

        # Authenticated user can create
        self.client.force_authenticate(user=self.user)
        response = self.client.post(url, {"location_id": self.user_room.id}, format="json")
        assert response.status_code == status.HTTP_201_CREATED

        # Staff can create
        self.client.force_authenticate(user=self.staff)
        response = self.client.post(url, {"location_id": self.staff_room.id}, format="json")
        assert response.status_code == status.HTTP_201_CREATED
