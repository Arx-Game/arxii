"""PersonaViewSet visibility: OOC system/narrator personas are hidden (#643)."""

from django.test import tag
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import InteractionFactory, PersonaFactory, SceneFactory
from world.scenes.models import Persona


class PersonaViewSetSystemVisibilityTestCase(APITestCase):
    """The combat Narrator (is_system=True) must not appear in the persona picker."""

    def setUp(self) -> None:
        self.account = AccountFactory()
        self.client.force_authenticate(user=self.account)

    def test_system_personas_excluded_from_list(self) -> None:
        Persona.objects.all().delete()
        identity = CharacterSheetFactory()
        player_data, _ = PlayerDataFactory._meta.model.objects.get_or_create(
            account=self.account,
        )
        roster_entry = RosterEntryFactory(character_sheet__character=identity.character)
        RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)

        visible = PersonaFactory(character_sheet=identity.character.sheet_data, name="Visible")
        hidden = PersonaFactory(
            character_sheet=identity.character.sheet_data,
            name="SystemNarrator",
            is_system=True,
        )

        response = self.client.get(reverse("persona-list"))

        assert response.status_code == status.HTTP_200_OK
        returned_ids = {row["id"] for row in response.data["results"]}
        assert visible.id in returned_ids
        assert hidden.id not in returned_ids


class PersonaFilterByCharacterSheetTestCase(APITestCase):
    """``?character_sheet=<pk>`` is the in-game persona fetch, and it must not 500.

    ``frontend/src/game/personaQueries.ts`` requests
    ``/api/personas/?character_sheet=<pk>&page_size=100`` for the PersonaSwitcher,
    SelectedCharacterChip and PersonaTiles. The filter used to declare
    ``field_name="character_sheet__id"``, but CharacterSheet's pk IS its
    ``character`` OneToOne (``primary_key=True``), so there is no ``id`` field to
    traverse to and Django parsed the segment as a lookup on the ForeignKey:
    ``FieldError: Unsupported lookup 'id__exact' for ForeignKey``. Every one of
    those requests was a 500 in production (digest #3736).
    """

    def setUp(self) -> None:
        self.account = AccountFactory()
        self.client.force_authenticate(user=self.account)

    def test_filtering_by_character_sheet_returns_only_that_sheets_personas(self) -> None:
        Persona.objects.all().delete()
        mine = CharacterSheetFactory()
        theirs = CharacterSheetFactory()
        # Another player's list holds only the face that hides nothing (#5403).
        wanted = mine.primary_persona
        unwanted = theirs.primary_persona

        response = self.client.get(reverse("persona-list"), {"character_sheet": mine.pk})

        assert response.status_code == status.HTTP_200_OK
        returned_ids = {row["id"] for row in response.data["results"]}
        assert wanted.id in returned_ids
        assert unwanted.id not in returned_ids


class PersonaFilterBySceneTestCase(APITestCase):
    """``?scene=<pk>`` names who spoke in a scene, so it answers whom the scene is open to."""

    def setUp(self) -> None:
        self.participant = AccountFactory()
        self.speaker = PersonaFactory()
        self.private = SceneFactory(
            privacy_mode=ScenePrivacyMode.PRIVATE, participants=[self.participant]
        )
        self.public = SceneFactory()
        for scene in (self.private, self.public):
            InteractionFactory(scene=scene, persona=self.speaker)

    def speakers(self, scene) -> set[int]:
        response = self.client.get(reverse("persona-list"), {"scene": scene.pk})
        assert response.status_code == status.HTTP_200_OK, response.data
        return {row["id"] for row in response.data["results"]}

    @tag("regression")
    def test_a_private_scene_names_nobody_to_an_outsider(self) -> None:
        """Regression for #5034. The list named who spoke in a private scene to any player."""
        self.client.force_authenticate(user=AccountFactory())
        assert self.speakers(self.private) == set()

    @tag("regression")
    def test_a_private_scene_names_nobody_signed_out(self) -> None:
        """Regression for #5034. The same list answered a visitor who was not signed in."""
        assert self.speakers(self.private) == set()

    def test_the_people_a_scene_is_open_to_still_read_its_speakers(self) -> None:
        assert self.speakers(self.public) == {self.speaker.pk}
        self.client.force_authenticate(user=self.participant)
        assert self.speakers(self.private) == {self.speaker.pk}
        self.client.force_authenticate(user=AccountFactory(is_staff=True))
        assert self.speakers(self.private) == {self.speaker.pk}
