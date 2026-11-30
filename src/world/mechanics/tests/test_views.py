"""Tests for mechanics API views."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.models import PlayerData
from world.character_sheets.factories import CharacterSheetFactory
from world.mechanics.factories import (
    ModifierCategoryFactory,
    ModifierTargetFactory,
)
from world.roster.factories import RosterEntryFactory, RosterTenureFactory


class ModifierCategoryViewSetTests(TestCase):
    """Tests for ModifierCategoryViewSet."""

    @classmethod
    def setUpTestData(cls):
        """Set up test data."""
        User = get_user_model()
        cls.user = User.objects.create_user(username="testuser", password="testpass")
        cls.category1 = ModifierCategoryFactory(name="TestStat", display_order=1)
        cls.category2 = ModifierCategoryFactory(name="TestMagic", display_order=2)

    def setUp(self):
        """Set up test client."""
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_list_categories_authenticated(self):
        """Authenticated users can list categories."""
        response = self.client.get("/api/mechanics/categories/")
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) >= 2
        names = [c["name"] for c in response.data]
        assert "TestStat" in names
        assert "TestMagic" in names

    def test_list_categories_unauthenticated(self):
        """Unauthenticated users cannot list categories."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/mechanics/categories/")
        # DRF returns 403 for unauthenticated requests with SessionAuthentication
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

    def test_retrieve_category(self):
        """Can retrieve a single category."""
        response = self.client.get(f"/api/mechanics/categories/{self.category1.id}/")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["name"] == "TestStat"
        assert response.data["display_order"] == 1

    def test_categories_are_read_only(self):
        """Viewset is read-only; POST should fail."""
        response = self.client.post(
            "/api/mechanics/categories/",
            {"name": "NewCategory", "display_order": 99},
            format="json",
        )
        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED


class ModifierTargetViewSetTests(TestCase):
    """Tests for ModifierTargetViewSet."""

    @classmethod
    def setUpTestData(cls):
        """Set up test data."""
        User = get_user_model()
        cls.user = User.objects.create_user(username="testuser", password="testpass")
        cls.category1 = ModifierCategoryFactory(name="TypeTestCategory1")
        cls.category2 = ModifierCategoryFactory(name="TypeTestCategory2")
        cls.type1 = ModifierTargetFactory(name="TypeA", category=cls.category1, is_active=True)
        cls.type2 = ModifierTargetFactory(name="TypeB", category=cls.category1, is_active=True)
        cls.type3 = ModifierTargetFactory(name="TypeC", category=cls.category2, is_active=True)
        cls.inactive_type = ModifierTargetFactory(
            name="InactiveType", category=cls.category1, is_active=False
        )

    def setUp(self):
        """Set up test client."""
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_list_types_authenticated(self):
        """Authenticated users can list modifier types."""
        response = self.client.get("/api/mechanics/modifier-targets/")
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) >= 3
        names = [t["name"] for t in response.data]
        assert "TypeA" in names
        assert "TypeB" in names
        assert "TypeC" in names

    def test_list_excludes_inactive(self):
        """Inactive modifier types are not listed."""
        response = self.client.get("/api/mechanics/modifier-targets/")
        names = [t["name"] for t in response.data]
        assert "InactiveType" not in names

    def test_list_types_unauthenticated(self):
        """Unauthenticated users cannot list types."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/mechanics/modifier-targets/")
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

    def test_filter_by_category(self):
        """Can filter modifier targets by category name."""
        url = f"/api/mechanics/modifier-targets/?category={self.category1.name}"
        response = self.client.get(url)
        assert response.status_code == status.HTTP_200_OK
        # Should have TypeA, TypeB but not TypeC (different category)
        names = [t["name"] for t in response.data]
        assert "TypeA" in names
        assert "TypeB" in names
        assert "TypeC" not in names

    def test_filter_by_is_active(self):
        """Can filter by is_active status."""
        # First make inactive type visible by adding it to queryset
        # Note: The viewset filters is_active=True by default, so we test the filter
        response = self.client.get("/api/mechanics/modifier-targets/?is_active=true")
        assert response.status_code == status.HTTP_200_OK
        names = [t["name"] for t in response.data]
        assert "InactiveType" not in names

    def test_retrieve_type(self):
        """Can retrieve a single modifier type."""
        response = self.client.get(f"/api/mechanics/modifier-targets/{self.type1.id}/")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["name"] == "TypeA"
        assert response.data["category_name"] == "TypeTestCategory1"

    def test_types_are_read_only(self):
        """Viewset is read-only; POST should fail."""
        response = self.client.post(
            "/api/mechanics/modifier-targets/",
            {"name": "NewType", "category": self.category1.id},
            format="json",
        )
        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED


class CharacterModifierViewSetTests(TestCase):
    """Tests for CharacterModifierViewSet.

    Note: modifier_target is now derived from source.distinction_effect.target.
    CharacterModifierFactory creates sources with DistinctionEffects.
    """

    @classmethod
    def setUpTestData(cls):
        """Set up test data."""
        from world.distinctions.factories import (
            CharacterDistinctionFactory,
            DistinctionEffectFactory,
            DistinctionFactory,
        )
        from world.mechanics.models import CharacterModifier, ModifierSource

        User = get_user_model()
        cls.user = User.objects.create_user(username="testuser", password="testpass")
        cls.sheet1 = CharacterSheetFactory()
        cls.sheet2 = CharacterSheetFactory()
        # The user plays the first character and is a stranger to the second.
        RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=cls.sheet1),
            player_data=PlayerData.objects.get_or_create(account=cls.user)[0],
            player_number=1,
            end_date=None,
        )
        cls.category = ModifierCategoryFactory(name="ModTestCategory")
        cls.modifier_target1 = ModifierTargetFactory(name="ModType1", category=cls.category)
        cls.modifier_target2 = ModifierTargetFactory(name="ModType2", category=cls.category)

        # Create distinction effects targeting our modifier types
        cls.distinction1 = DistinctionFactory()
        cls.effect1 = DistinctionEffectFactory(
            distinction=cls.distinction1, target=cls.modifier_target1
        )
        cls.effect2 = DistinctionEffectFactory(
            distinction=cls.distinction1, target=cls.modifier_target2
        )

        # Create character distinctions and sources
        cls.char_dist1 = CharacterDistinctionFactory(
            character=cls.sheet1, distinction=cls.distinction1
        )
        cls.source1 = ModifierSource.objects.create(
            distinction_effect=cls.effect1, character_distinction=cls.char_dist1
        )
        cls.source2 = ModifierSource.objects.create(
            distinction_effect=cls.effect2, character_distinction=cls.char_dist1
        )

        cls.char_dist2 = CharacterDistinctionFactory(
            character=cls.sheet2, distinction=cls.distinction1
        )
        cls.source3 = ModifierSource.objects.create(
            distinction_effect=cls.effect1, character_distinction=cls.char_dist2
        )

        # Create modifiers
        cls.modifier1 = CharacterModifier.objects.create(
            character=cls.sheet1, target=cls.effect1.target, value=10, source=cls.source1
        )
        cls.modifier2 = CharacterModifier.objects.create(
            character=cls.sheet1, target=cls.effect2.target, value=-5, source=cls.source2
        )
        cls.modifier3 = CharacterModifier.objects.create(
            character=cls.sheet2, target=cls.effect1.target, value=20, source=cls.source3
        )

    def setUp(self):
        """Set up test client."""
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _get_results(self, response_data):
        """Extract results from paginated or non-paginated response."""
        if isinstance(response_data, dict) and "results" in response_data:
            return response_data["results"]
        return response_data

    def test_a_player_lists_only_the_modifiers_of_characters_they_play(self):
        """A modifier names where it came from (a card, a marking), so it is the
        character's own player's and staff's to read (#5283)."""
        response = self.client.get("/api/mechanics/character-modifiers/")
        assert response.status_code == status.HTTP_200_OK
        data = self._get_results(response.data)
        assert {row["id"] for row in data} == {self.modifier1.id, self.modifier2.id}

    def test_another_characters_modifier_is_not_found(self):
        response = self.client.get(f"/api/mechanics/character-modifiers/{self.modifier3.id}/")
        assert response.status_code == status.HTTP_404_NOT_FOUND
        listed = self.client.get(f"/api/mechanics/character-modifiers/?character={self.sheet2.pk}")
        assert self._get_results(listed.data) == []

    def test_staff_list_every_characters_modifiers(self):
        staff = get_user_model().objects.create_user(
            username="modstaff", password="testpass", is_staff=True
        )
        self.client.force_authenticate(user=staff)
        response = self.client.get("/api/mechanics/character-modifiers/")
        data = self._get_results(response.data)
        assert {row["id"] for row in data} >= {
            self.modifier1.id,
            self.modifier2.id,
            self.modifier3.id,
        }

    def test_list_modifiers_unauthenticated(self):
        """Unauthenticated users cannot list modifiers."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/mechanics/character-modifiers/")
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

    def test_filter_by_character(self):
        """Can filter modifiers by character (CharacterSheet PK = ObjectDB PK)."""
        # CharacterSheet.pk is the ObjectDB pk
        response = self.client.get(
            f"/api/mechanics/character-modifiers/?character={self.sheet1.pk}"
        )
        assert response.status_code == status.HTTP_200_OK
        data = self._get_results(response.data)
        # Should only have modifiers for sheet1 (we created 2)
        assert len(data) == 2
        for mod in data:
            assert mod["character"] == self.sheet1.pk

    def test_retrieve_modifier(self):
        """Can retrieve a single modifier."""
        response = self.client.get(f"/api/mechanics/character-modifiers/{self.modifier1.id}/")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["value"] == 10
        assert response.data["modifier_target_name"] == "ModType1"
        assert response.data["category_name"] == "ModTestCategory"

    def test_modifiers_are_read_only(self):
        """Viewset is read-only; POST should fail."""
        response = self.client.post(
            "/api/mechanics/character-modifiers/",
            {
                "character": self.sheet1.pk,
                "value": 15,
            },
            format="json",
        )
        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

    def test_serializer_includes_source(self):
        """Serializer includes source object with type and display."""
        response = self.client.get(f"/api/mechanics/character-modifiers/{self.modifier1.id}/")
        assert response.status_code == status.HTTP_200_OK
        assert "source" in response.data
        # Source is an object with source_type and source_display
        source = response.data["source"]
        assert "source_type" in source
        assert "source_display" in source
        # Source is from distinction
        assert source["source_type"] == "distinction"
        assert "Distinction:" in source["source_display"]

    def test_serializer_includes_modifier_target_info(self):
        """Serializer includes modifier_target_id and modifier_target_name from source."""
        response = self.client.get(f"/api/mechanics/character-modifiers/{self.modifier1.id}/")
        assert response.status_code == status.HTTP_200_OK
        # modifier_target is derived from source.distinction_effect.target
        assert response.data["modifier_target_id"] == self.modifier_target1.id
        assert response.data["modifier_target_name"] == "ModType1"
