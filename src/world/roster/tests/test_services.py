"""
Tests for roster services and business logic.
"""

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import (
    CharacterFactory,
    PlayerDataFactory,
    RosterEntryFactory,
    RosterFactory,
)
from world.roster.models import RosterApplication
from world.roster.models.choices import RosterType


class PlayerDataServiceTestCase(TestCase):
    """Test PlayerData methods for character management"""

    def setUp(self):
        """Set up test data for each test"""
        self.player_data = PlayerDataFactory()
        self.character = CharacterSheetFactory().character
        self.roster = RosterFactory(roster_type=RosterType.ACTIVE, is_active=True)
        self.roster_entry = RosterEntryFactory(
            character_sheet__character=self.character,
            roster=self.roster,
        )

    def test_get_available_characters_excludes_non_roster(self):
        """Test that non-roster characters aren't available even with tenure"""
        from world.roster.factories import RosterTenureFactory

        # Create character with roster entry in inactive roster
        non_roster_char = CharacterFactory()
        inactive_roster = RosterFactory(roster_type=RosterType.INACTIVE, is_active=False)
        non_roster_entry = RosterEntryFactory(
            character_sheet__character=non_roster_char,
            roster=inactive_roster,
        )

        RosterTenureFactory(
            player_data=self.player_data,
            roster_entry=non_roster_entry,
            player_number=1,
        )

        available = self.player_data.get_available_characters()

        assert len(available) == 0

    def test_get_pending_applications(self):
        """Test getting player's pending applications"""
        # Create a second character for the approved application
        character2 = CharacterSheetFactory().character
        RosterEntryFactory(character_sheet=character2.sheet_data, roster=self.roster)

        # Create pending application
        app = RosterApplication.objects.create(
            player_data=self.player_data,
            character=self.character.sheet_data,
            application_text="Test application",
        )

        # Create approved application for different character (should not be included)
        RosterApplication.objects.create(
            player_data=self.player_data,
            character=character2.sheet_data,
            application_text="Approved app",
            status="approved",
        )

        pending = self.player_data.get_pending_applications()

        assert pending.count() == 1
        assert pending.first() == app

    def test_staff_can_approve_applications(self):
        """Test that staff players can approve applications"""
        # Make account staff
        self.player_data.account.is_staff = True
        self.player_data.account.save()

        assert self.player_data.can_approve_applications()

    def test_non_staff_cannot_approve_applications(self):
        """Test that non-staff players cannot approve applications by default"""
        assert not self.player_data.can_approve_applications()

    def test_staff_approval_scope(self):
        """Test that staff get full approval scope"""
        self.player_data.account.is_staff = True
        self.player_data.account.save()

        assert self.player_data.get_approval_scope() == "all"

    def test_non_staff_approval_scope(self):
        """Test that non-staff get no approval scope by default"""
        assert self.player_data.get_approval_scope() == "none"


class RosterPolicyServiceTestCase(TestCase):
    """Test policy validation methods for applications"""

    def setUp(self):
        """Set up test data for each test"""
        self.player_data = PlayerDataFactory()

        # Create different roster types for testing. roster_type (#2728) is what the
        # policy gate matches on now, not name — set it explicitly on every row here
        # (not just the restricted one) so this test's outcome never depends on
        # RosterFactory's cycling default landing on RosterType.RESTRICTED by chance.
        self.active_roster = RosterFactory(
            name="Active",
            roster_type=RosterType.ACTIVE,
            is_active=True,
            sort_order=1,
        )
        self.restricted_roster = RosterFactory(
            name="Restricted",
            roster_type=RosterType.RESTRICTED,
            is_active=True,
            sort_order=2,
        )
        self.inactive_roster = RosterFactory(
            name="Inactive",
            roster_type=RosterType.INACTIVE,
            is_active=False,
            sort_order=3,
        )

        # Create test characters in different rosters
        self.regular_character = CharacterFactory()
        self.regular_entry = RosterEntryFactory(
            character_sheet__character=self.regular_character,
            roster=self.active_roster,
        )

        self.restricted_character = CharacterFactory()
        self.restricted_entry = RosterEntryFactory(
            character_sheet__character=self.restricted_character,
            roster=self.restricted_roster,
        )

        self.inactive_character = CharacterFactory()
        self.inactive_entry = RosterEntryFactory(
            character_sheet__character=self.inactive_character,
            roster=self.inactive_roster,
        )

    def test_get_application_policy_issues_inactive_roster(self):
        """Test policy issues for characters in inactive rosters"""
        from world.roster.serializers import RosterApplicationCreateSerializer

        serializer = RosterApplicationCreateSerializer()
        issues = serializer.get_policy_issues(
            self.player_data,
            self.inactive_character,
        )

        # Inactive roster should be flagged
        assert len(issues) == 1
        assert issues[0]["code"] == "inactive_roster"
        assert issues[0]["message"] == "Character is in an inactive roster"
