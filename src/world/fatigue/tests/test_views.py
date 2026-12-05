"""Tests for fatigue API views."""

from django.test import tag
from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from world.action_points.models import ActionPointPool
from world.character_sheets.factories import CharacterSheetFactory
from world.fatigue.models import FatiguePool
from world.fatigue.services import get_or_create_fatigue_pool
from world.roster.factories import RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.stories.tests.played_by import play_as


class RestViewTests(APITestCase):
    """Tests for POST /api/fatigue/rest/."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.account = AccountFactory()
        cls.sheet = CharacterSheetFactory()
        cls.tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=cls.sheet.character,
            player_data__account=cls.account,
        )
        set_selected_entry(cls.tenure.player_data, cls.tenure.roster_entry)

    def setUp(self) -> None:
        from evennia import create_object

        FatiguePool.flush_instance_cache()
        ActionPointPool.flush_instance_cache()
        self.room = create_object("typeclasses.rooms.Room", key="RestViewHomeRoom", nohome=True)
        self.sheet.character.location = self.room
        self.sheet.character.home = self.room
        self.sheet.character.save()
        self.client.force_authenticate(user=self.account)

    def test_rest_succeeds(self) -> None:
        """POST rest wipes fatigue (#5381 ruling 60)."""
        ActionPointPool.objects.create(
            character=self.sheet,
            current=200,
            maximum=200,
        )
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.physical_current = 20
        pool.save()

        response = self.client.post("/api/fatigue/rest/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["detail"], "You rest and feel refreshed.")

        pool.refresh_from_db()
        self.assertEqual(pool.physical_current, 0)

    def test_rest_spends_ap(self) -> None:
        """Resting should deduct the configured AP cost."""
        ap_pool = ActionPointPool.objects.create(
            character=self.sheet,
            current=200,
            maximum=200,
        )
        self.client.post("/api/fatigue/rest/")
        ap_pool.refresh_from_db()
        self.assertEqual(ap_pool.current, 200 - 25)

    def test_rest_twice_is_two_rests(self) -> None:
        """Rest "has no daily limit" (#5381 ruling 60): a second Rest succeeds and costs again."""
        ap_pool = ActionPointPool.objects.create(
            character=self.sheet,
            current=200,
            maximum=200,
        )

        first = self.client.post("/api/fatigue/rest/")
        second = self.client.post("/api/fatigue/rest/")

        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        ap_pool.refresh_from_db()
        self.assertEqual(ap_pool.current, 150)

    def test_rest_fails_with_insufficient_ap(self) -> None:
        """Cannot rest without enough AP."""
        ActionPointPool.objects.create(
            character=self.sheet,
            current=24,
            maximum=200,
        )
        response = self.client.post("/api/fatigue/rest/")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("action points", response.data["detail"].lower())

    @tag("regression")
    def test_rests_as_the_selected_character_not_another_of_the_account(self) -> None:
        """Regression for #5288. An account that plays two characters rests the selected one."""
        other = CharacterSheetFactory()
        other.character.location = self.room
        other.character.home = self.room
        other.character.save()
        play_as(self.account, other)
        mine = ActionPointPool.objects.create(character=self.sheet, current=200, maximum=200)
        hers = ActionPointPool.objects.create(character=other, current=200, maximum=200)
        for sheet in (self.sheet, other):
            pool = get_or_create_fatigue_pool(sheet)
            pool.physical_current = 20
            pool.save()

        response = self.client.post("/api/fatigue/rest/")

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        # The selected character paid and was wiped; the account's other character was not.
        mine.refresh_from_db()
        hers.refresh_from_db()
        self.assertEqual((mine.current, hers.current), (175, 200))
        self.assertEqual(get_or_create_fatigue_pool(self.sheet).physical_current, 0)
        self.assertEqual(get_or_create_fatigue_pool(other).physical_current, 20)

    def test_unauthenticated_returns_403(self) -> None:
        """Unauthenticated requests should be rejected."""
        self.client.force_authenticate(user=None)
        response = self.client.post("/api/fatigue/rest/")
        self.assertIn(
            response.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )

    def test_no_active_character_returns_404(self) -> None:
        """Account without a roster entry should get 404."""
        other_account = AccountFactory()
        self.client.force_authenticate(user=other_account)
        response = self.client.post("/api/fatigue/rest/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
