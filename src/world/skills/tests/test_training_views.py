"""Tests for the TrainingAllocationViewSet API.

The acting character is resolved via the durable selection
(``PlayerData.selected_entry``, #3412) through ``ActingPersonaMixin``, never
``request.user.puppet``: under ``MULTISESSION_MODE = 3`` that property is a
list, not a single object, which is how this endpoint 500'd in production
(#3935, same class as Sentry ARX2-7 — see
``world.missions.tests.test_journal_actor``).
"""

from __future__ import annotations

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory


class TrainingAllocationViewSetTests(TestCase):
    """The gate; what a player does here is in ``test_earning_your_keep_journeys``."""

    def test_requires_active_puppet(self):
        client = APIClient()
        client.force_authenticate(user=AccountFactory())
        response = client.get("/api/skills/training-allocations/")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
