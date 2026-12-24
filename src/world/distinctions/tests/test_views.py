"""
Tests for distinctions API views.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from world.character_creation.constants import OfferChapter
from world.character_creation.factories import CharacterDraftFactory, DistinctionOfferFactory
from world.distinctions.factories import (
    DistinctionCategoryFactory,
    DistinctionFactory,
    DistinctionTagFactory,
)


class DistinctionCategoryViewSetTests(TestCase):
    """Tests for DistinctionCategoryViewSet."""

    @classmethod
    def setUpTestData(cls):
        """Set up test data."""
        User = get_user_model()
        cls.user = User.objects.create_user(username="testuser", password="testpass")
        DistinctionCategoryFactory(name="TestPhysical", display_order=1)
        DistinctionCategoryFactory(name="TestMental", display_order=2)

    def setUp(self):
        """Set up test client."""
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_list_categories_unauthenticated(self):
        """Unauthenticated users cannot list categories."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/distinctions/categories/")
        # DRF returns 403 for unauthenticated requests with SessionAuthentication
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

    def test_list_categories_authenticated(self):
        """Authenticated users can list categories."""
        response = self.client.get("/api/distinctions/categories/")
        assert response.status_code == status.HTTP_200_OK
        # Includes seeded categories from migration + our test categories
        assert len(response.data) >= 2
        names = [c["name"] for c in response.data]
        assert "TestPhysical" in names
        assert "TestMental" in names


class DistinctionViewSetTests(TestCase):
    """Tests for DistinctionViewSet."""

    @classmethod
    def setUpTestData(cls):
        """Set up test data."""
        User = get_user_model()
        cls.user = User.objects.create_user(username="testuser", password="testpass")
        cls.category = DistinctionCategoryFactory(name="TestCategory")
        cls.tag = DistinctionTagFactory(name="Combat")
        cls.distinction1 = DistinctionFactory(
            name="Strong",
            category=cls.category,
            description="Physically strong",
            is_active=True,
        )
        cls.distinction1.tags.add(cls.tag)
        cls.distinction2 = DistinctionFactory(
            name="Weak",
            category=cls.category,
            description="Physically weak",
            cost_per_rank=-5,
            is_active=True,
        )
        DistinctionFactory(name="Inactive", is_active=False)

    def setUp(self):
        """Set up test client."""
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_list_excludes_inactive(self):
        """Inactive distinctions are not listed."""
        response = self.client.get("/api/distinctions/distinctions/")
        names = [d["name"] for d in response.data]
        assert "Inactive" not in names

    def test_filter_by_category(self):
        """Can filter distinctions by category slug."""
        other_category = DistinctionCategoryFactory(name="OtherTestCategory")
        DistinctionFactory(name="Smart", category=other_category, is_active=True)

        response = self.client.get(f"/api/distinctions/distinctions/?category={self.category.slug}")
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 2
        for d in response.data:
            assert d["category_slug"] == self.category.slug

    def test_search_by_name(self):
        """Can search distinctions by name."""
        response = self.client.get("/api/distinctions/distinctions/?search=Strong")
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert response.data[0]["name"] == "Strong"

    def test_search_by_description(self):
        """Can search distinctions by description."""
        response = self.client.get("/api/distinctions/distinctions/?search=weak")
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert response.data[0]["name"] == "Weak"

    def test_search_by_tag(self):
        """Can search distinctions by tag name."""
        response = self.client.get("/api/distinctions/distinctions/?search=Combat")
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert response.data[0]["name"] == "Strong"

    def test_unauthenticated_access_denied(self):
        """Unauthenticated users cannot access distinctions."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/distinctions/distinctions/")
        # DRF returns 403 for unauthenticated requests with SessionAuthentication
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

    def test_distinctions_ordered_by_cost_descending(self):
        """Distinctions should be ordered by cost descending, then name ascending."""
        DistinctionFactory(
            name="Expensive", category=self.category, cost_per_rank=20, is_active=True
        )
        DistinctionFactory(name="Cheap", category=self.category, cost_per_rank=5, is_active=True)
        DistinctionFactory(
            name="Disadvantage", category=self.category, cost_per_rank=-10, is_active=True
        )
        DistinctionFactory(name="Medium", category=self.category, cost_per_rank=10, is_active=True)

        response = self.client.get("/api/distinctions/distinctions/")
        assert response.status_code == status.HTTP_200_OK

        names = [d["name"] for d in response.data]
        # Verify relative ordering: expensive > medium > cheap > disadvantage
        assert names.index("Expensive") < names.index("Medium")
        assert names.index("Medium") < names.index("Cheap")
        assert names.index("Cheap") < names.index("Disadvantage")


class DraftDistinctionViewSetTests(TestCase):
    """Tests for DraftDistinctionViewSet."""

    @classmethod
    def setUpTestData(cls):
        """Set up test data."""
        User = get_user_model()
        cls.user = User.objects.create_user(username="testuser", password="testpass")
        cls.other_user = User.objects.create_user(username="otheruser", password="testpass")
        cls.category = DistinctionCategoryFactory(name="DraftTestCategory")
        cls.distinction = DistinctionFactory(
            name="Strong",
            category=cls.category,
            cost_per_rank=10,
            max_rank=3,
            is_active=True,
        )
        cls.distinction2 = DistinctionFactory(
            name="Tough",
            category=cls.category,
            cost_per_rank=5,
            is_active=True,
        )

    def setUp(self):
        """Set up test client and draft."""
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.draft = CharacterDraftFactory(account=self.user, draft_data={})

    def _offer_for(self, distinction) -> int:
        """A CG-earned APPEARANCE offer id for this distinction (#3675)."""
        return DistinctionOfferFactory(distinction=distinction, chapter=OfferChapter.APPEARANCE).id

    def test_a_legacy_entry_comes_back_with_its_lists(self):
        """An entry stored before the offers system has no lists; the API fills them (#5102)."""
        self.draft.draft_data["distinctions"] = [
            {"distinction_id": self.distinction.id, "rank": 1, "cost": 10, "notes": "kept"}
        ]
        self.draft.save()

        response = self.client.get(f"/api/distinctions/drafts/{self.draft.id}/distinctions/")
        assert response.status_code == status.HTTP_200_OK
        entry = response.data[0]
        assert (entry["offer_ids"], entry["sources"], entry["arrivals"]) == ([], [], [])
        assert entry["notes"] == "kept"

    def test_access_other_users_draft_denied(self):
        """Cannot access another user's draft."""
        other_draft = CharacterDraftFactory(account=self.other_user)
        response = self.client.get(f"/api/distinctions/drafts/{other_draft.id}/distinctions/")
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_unauthenticated_access_denied(self):
        """Unauthenticated users cannot access draft distinctions."""
        self.client.force_authenticate(user=None)
        response = self.client.get(f"/api/distinctions/drafts/{self.draft.id}/distinctions/")
        # DRF returns 403 for unauthenticated requests with SessionAuthentication
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

    # =========================================================================
    # Sync endpoint tests
    # =========================================================================

    def test_sync_distinctions_not_a_list(self):
        """Syncing with non-list data returns 400."""
        response = self.client.put(
            f"/api/distinctions/drafts/{self.draft.id}/distinctions/sync/",
            {"distinctions": "not a list"},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "must be a list" in response.data["detail"].lower()

    def test_sync_distinctions_missing_field(self):
        """Syncing without distinctions field returns 400."""
        response = self.client.put(
            f"/api/distinctions/drafts/{self.draft.id}/distinctions/sync/",
            {},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "required" in response.data["detail"].lower()


class SpeciesInnateGateTests(TestCase):
    """#2846: a distinction the drafted species grants innately is unselectable."""

    @classmethod
    def setUpTestData(cls):
        from world.magic.constants import GiftKind
        from world.magic.factories import GiftFactory
        from world.species.factories import (
            SpeciesFactory,
            SpeciesGiftGrantFactory,
            ensure_sunlight_distinctions,
        )

        User = get_user_model()
        cls.user = User.objects.create_user(username="innateuser", password="testpass")
        cls.bane, _allergy = ensure_sunlight_distinctions()
        cls.vampire = SpeciesFactory(name="Vampire")
        SpeciesGiftGrantFactory(
            species=cls.vampire,
            gift=GiftFactory(name="Vampire Blood", kind=GiftKind.MINOR),
            drawback_distinction=cls.bane,
        )
        cls.human = SpeciesFactory(name="Human")

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _draft(self, species):
        return CharacterDraftFactory(account=self.user, draft_data={}, selected_species=species)

    def _offer_for(self, distinction) -> int:
        """A CG-earned APPEARANCE offer id for this distinction (#3675)."""
        return DistinctionOfferFactory(distinction=distinction, chapter=OfferChapter.APPEARANCE).id

    def test_vampire_cannot_select_innate_bane(self):
        draft = self._draft(self.vampire)
        response = self.client.post(
            f"/api/distinctions/drafts/{draft.id}/distinctions/",
            {"distinction_id": self.bane.id},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "innate" in str(response.data)

    def test_vampire_cannot_sync_in_innate_bane(self):
        draft = self._draft(self.vampire)
        response = self.client.put(
            f"/api/distinctions/drafts/{draft.id}/distinctions/sync/",
            {"distinctions": [{"id": self.bane.id, "rank": 1}]},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_human_may_take_bane_for_reimbursement(self):
        """The voluntary path: negative cost lands in the draft entry (#2846)."""
        draft = self._draft(self.human)
        response = self.client.post(
            f"/api/distinctions/drafts/{draft.id}/distinctions/",
            {"distinction_id": self.bane.id, "offer_id": self._offer_for(self.bane)},
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["cost"] < 0

    def test_vampire_may_take_unrelated_distinction(self):
        draft = self._draft(self.vampire)
        other = DistinctionFactory(name="Iron Stomach", is_active=True)
        response = self.client.post(
            f"/api/distinctions/drafts/{draft.id}/distinctions/",
            {"distinction_id": other.id, "offer_id": self._offer_for(other)},
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED
