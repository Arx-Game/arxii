"""Tests for the dreams API view (#3003)."""

from datetime import timedelta

from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from world.conditions.models import ConditionTemplate
from world.conditions.services import get_condition_instance
from world.dreams.tests import DreamSleeperTestMixin
from world.relationships.factories import CharacterRelationshipFactory
from world.roster.factories import RosterTenureFactory
from world.vitals.constants import SLEEPING_CONDITION_NAME
from world.vitals.seeds import (
    ensure_dream_room,
    ensure_foundational_capabilities,
    ensure_sleeping_condition,
)


@override_settings(SEED_SAMPLE_CONTENT=True)
class CharacterDreamStateViewTests(DreamSleeperTestMixin, APITestCase):
    """Tests for GET /api/dreams/<character_id>/.

    Gates on SEED_SAMPLE_CONTENT (#2698), same as the rest of the dreams suite.
    """

    def setUp(self) -> None:
        ensure_foundational_capabilities()
        ensure_sleeping_condition()
        ensure_dream_room()
        self.template = ConditionTemplate.objects.get(name=SLEEPING_CONDITION_NAME)

        self.sheet = self._sleeping_sheet("Dreamer")
        self.account = AccountFactory()
        self.tenure = RosterTenureFactory(
            roster_entry__character_sheet=self.sheet,
            player_data__account=self.account,
        )
        self.staff_account = AccountFactory(is_staff=True)
        self.stranger_account = AccountFactory()
        self.url = f"/api/dreams/{self.sheet.pk}/"
        self.client.force_authenticate(user=self.account)

    def test_staff_reads_any_character(self) -> None:
        self.client.force_authenticate(user=self.staff_account)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["is_dreamside"])

    def test_stranger_gets_404_not_403(self) -> None:
        self.client.force_authenticate(user=self.stranger_account)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_unknown_character_404(self) -> None:
        self.client.force_authenticate(user=self.staff_account)
        response = self.client.get("/api/dreams/999999/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_dreamwalk_candidates_includes_lapsed_suppression(self) -> None:
        """A Sleeping condition whose suppression window has passed still counts (#3003).

        Mirrors get_active_conditions's canonical "active" predicate: suppressed
        AND past suppressed_until means active again, same as perceives_dreamside
        would report via has_condition.
        """
        bonded = self._sleeping_sheet("LapsedSuppression")
        CharacterRelationshipFactory(
            source=self.sheet,
            target=bonded,
            is_soul_tether=True,
        )
        instance = get_condition_instance(bonded.character, self.template, include_suppressed=True)
        instance.is_suppressed = True
        instance.suppressed_until = timezone.now() - timedelta(minutes=1)
        instance.save()

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        candidate_ids = {entry["persona_id"] for entry in response.data["dreamwalk_candidates"]}
        self.assertIn(bonded.primary_persona.pk, candidate_ids)
