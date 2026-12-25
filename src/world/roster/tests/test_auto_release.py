"""The weekly sweep where the Available shelf was never seeded (#5363)."""

from __future__ import annotations

from datetime import timedelta

from django.test import TestCase, tag
from django.utils import timezone

from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.types import ActivityState
from world.roster.factories import (
    RosterEntryFactory,
    RosterFactory,
    RosterTenureFactory,
)
from world.roster.models.choices import ActivityRequirement, CreationProvenance, RosterType
from world.roster.services.activity import sweep_activity_states


def _played_character(
    *,
    requirement: str = ActivityRequirement.HIGH,
    days_inactive: int = 400,
    provenance: str = CreationProvenance.STAFF,
    shelf: str = RosterType.ACTIVE,
):
    """A character on ``shelf`` with an open tenure and a stale login.

    Staff provenance by default: a roster character. PLAYER provenance is an
    original character, which the sweep never releases (#3996).
    """
    sheet = CharacterSheetFactory()
    entry = RosterEntryFactory(
        character_sheet=sheet,
        roster=RosterFactory(roster_type=shelf),
        activity_requirement=requirement,
        creation_provenance=provenance,
    )
    tenure = RosterTenureFactory(roster_entry=entry, end_date=None)
    account = tenure.player_data.account
    account.last_login = timezone.now() - timedelta(days=days_inactive)
    account.save(update_fields=["last_login"])
    return sheet, entry, tenure


class SweepWithoutAvailableShelfTests(TestCase):
    """The weekly task must not crash where the Available shelf was never seeded."""

    @tag("regression")
    def test_the_sweep_runs_and_changes_nothing_when_the_available_shelf_is_missing(self):
        """Regression for #5363. The sweep raised Roster.DoesNotExist and the task failed."""
        sheet, _entry, tenure = _played_character(requirement=ActivityRequirement.HIGH)

        result = sweep_activity_states()

        sheet.refresh_from_db()
        tenure.refresh_from_db()
        self.assertEqual(result, {"flipped_to_inactive": 0, "hiatus_expired": 0})
        self.assertEqual(sheet.activity_state, ActivityState.ACTIVE)
        self.assertIsNone(tenure.end_date)
