"""The area, the beginning and the species a draft may pick (#5034)."""

from __future__ import annotations

from django.test import TestCase, tag
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_creation.constants import StartingAreaAccessLevel
from world.character_creation.factories import (
    BeginningsFactory,
    CharacterDraftFactory,
    StartingAreaFactory,
)
from world.species.factories import SpeciesFactory


class DraftOriginChoicesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.account = AccountFactory(username="origin_choices")
        cls.staff = AccountFactory(username="origin_choices_staff", is_staff=True)
        cls.area = StartingAreaFactory()
        cls.beginning = BeginningsFactory(starting_area=cls.area)
        cls.retired = BeginningsFactory(starting_area=cls.area, is_active=False)
        cls.species = SpeciesFactory()
        cls.beginning.allowed_species.add(cls.species)
        cls.other_species = SpeciesFactory()
        cls.other_area = StartingAreaFactory()
        cls.elsewhere = BeginningsFactory(starting_area=cls.other_area)
        cls.elsewhere.allowed_species.add(cls.other_species)
        cls.staff_area = StartingAreaFactory(access_level=StartingAreaAccessLevel.STAFF_ONLY)
        cls.staff_beginning = BeginningsFactory(starting_area=cls.staff_area)

    def _patch(self, body, *, account=None, **draft):
        account = account or self.account
        draft = CharacterDraftFactory(account=account, **draft)
        client = APIClient()
        client.force_authenticate(user=account)
        response = client.patch(f"/api/character-creation/drafts/{draft.pk}/", body, format="json")
        draft.refresh_from_db()
        return response, draft

    def _assert_refused(self, response, field):
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn(field, response.json())

    @tag("regression")
    def test_a_staff_area_is_refused(self):
        """Regression for #5034. The check was named for the read field, so DRF never
        called it for ``selected_area_id``."""
        response, draft = self._patch({"selected_area_id": self.staff_area.pk}, selected_area=None)
        self._assert_refused(response, "selected_area_id")
        self.assertIsNone(draft.selected_area_id)

    @tag("regression")
    def test_a_beginning_from_another_area_is_refused(self):
        """Regression for #5034."""
        response, _ = self._patch(
            {"selected_beginnings_id": self.elsewhere.pk}, selected_area=self.area
        )
        self._assert_refused(response, "selected_beginnings_id")

    @tag("regression")
    def test_a_retired_beginning_is_refused(self):
        """Regression for #5034."""
        response, _ = self._patch(
            {"selected_beginnings_id": self.retired.pk}, selected_area=self.area
        )
        self._assert_refused(response, "selected_beginnings_id")

    @tag("regression")
    def test_a_staff_beginning_is_refused_before_an_area_is_picked(self):
        """Regression for #5034. With no area on the draft there is none to compare, so
        the beginning's own area is asked the area's rule."""
        response, _ = self._patch(
            {"selected_beginnings_id": self.staff_beginning.pk}, selected_area=None
        )
        self._assert_refused(response, "selected_beginnings_id")

    @tag("regression")
    def test_a_species_the_beginning_does_not_offer_is_refused(self):
        """Regression for #5034."""
        response, _ = self._patch(
            {"selected_species_id": self.other_species.pk},
            selected_area=self.area,
            selected_beginnings=self.beginning,
        )
        self._assert_refused(response, "selected_species_id")

    def test_the_three_sent_together_are_judged_against_each_other(self):
        """The new area and beginning count, not the ones the draft held before."""
        body = {
            "selected_area_id": self.area.pk,
            "selected_beginnings_id": self.beginning.pk,
            "selected_species_id": self.species.pk,
        }
        response, draft = self._patch(
            body, selected_area=self.other_area, selected_beginnings=self.elsewhere
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(draft.selected_area_id, self.area.pk)
        self.assertEqual(draft.selected_beginnings_id, self.beginning.pk)
        self.assertEqual(draft.selected_species_id, self.species.pk)

    def test_each_can_be_picked_alone_and_cleared(self):
        for body in (
            {"selected_area_id": self.other_area.pk},
            {"selected_beginnings_id": self.beginning.pk},
            {"selected_species_id": self.species.pk},
            # What the Origin and Heritage pages send when the pick above changes.
            {
                "selected_area_id": self.other_area.pk,
                "selected_beginnings_id": None,
                "selected_species_id": None,
            },
        ):
            with self.subTest(body=body):
                response, draft = self._patch(
                    body, selected_area=self.area, selected_beginnings=self.beginning
                )
                self.assertEqual(response.status_code, 200, response.content)
                draft.delete()

    def test_staff_may_pick_a_staff_area(self):
        response, _ = self._patch(
            {
                "selected_area_id": self.staff_area.pk,
                "selected_beginnings_id": self.staff_beginning.pk,
            },
            account=self.staff,
            selected_area=None,
        )
        self.assertEqual(response.status_code, 200, response.content)
