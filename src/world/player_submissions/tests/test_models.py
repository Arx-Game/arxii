"""Tests for player submission models."""

from django.db import IntegrityError, transaction
from django.test import TestCase

from world.player_submissions.models import PlayerReport
from world.scenes.factories import PersonaFactory


class PlayerReportConstraintTest(TestCase):
    """Tests for DB constraints on PlayerReport."""

    def test_cannot_report_self(self) -> None:
        """CheckConstraint prevents reporter_persona == reported_persona."""
        persona = PersonaFactory()
        with self.assertRaises(IntegrityError):
            # Inner atomic() creates a savepoint so the constraint
            # violation does not poison the enclosing TestCase
            # transaction on Postgres.
            with transaction.atomic():
                PlayerReport.objects.create(
                    reporter_persona=persona,
                    reported_persona=persona,
                    behavior_description="self-report",
                )
