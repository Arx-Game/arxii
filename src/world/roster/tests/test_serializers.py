"""
Tests for roster serializers.
"""

from contextlib import contextmanager
import logging

from django.test import TestCase
from django.utils import timezone

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import (
    PlayerDataFactory,
    RosterEntryFactory,
    RosterTenureFactory,
    TenureMediaFactory,
)
from world.roster.models import ApplicationStatus
from world.roster.serializers import MyRosterEntrySerializer


class CharacterSerializerCovenantTestCase(TestCase):
    """The covenant identity summary on CharacterSerializer (#1446)."""

    def setUp(self):
        self.character = CharacterSheetFactory().character

    def test_covenant_prefers_the_engaged_row_only_for_the_owner_and_staff(self):
        """Two active DURANCE roles: which is engaged is the body as it is now, so staff read
        the engaged one (#1446) and anybody else reads the first sworn (#5403)."""
        from django.test import RequestFactory

        from world.character_sheets.factories import CharacterSheetFactory
        from world.covenants.factories import CharacterCovenantRoleFactory
        from world.roster.serializers import CharacterSerializer

        sheet = CharacterSheetFactory(character=self.character)
        first_role = CharacterCovenantRoleFactory(character_sheet=sheet, engaged=False)
        engaged_role = CharacterCovenantRoleFactory(character_sheet=sheet, engaged=True)

        for is_staff, role in ((True, engaged_role), (False, first_role)):
            with self.subTest(is_staff=is_staff):
                request = RequestFactory().get("/")
                request.user = AccountFactory(is_staff=is_staff)

                data = CharacterSerializer(
                    instance=self.character, context={"request": request}
                ).data

                assert data["covenant"] == {
                    "id": role.covenant.pk,
                    "name": role.covenant.name,
                    "role": role.covenant_role.name,
                }


class MyRosterEntrySerializerTestCase(TestCase):
    """Test the MyRosterEntrySerializer, including profile_picture_url."""

    @classmethod
    def setUpTestData(cls):
        """Create shared test data for all tests in this class."""
        cls.entry = RosterEntryFactory()
        cls.tenure = RosterTenureFactory(roster_entry=cls.entry)
        # The worn look (#4151): a picture with a 4:5 crop.
        cls.media_link = TenureMediaFactory(tenure=cls.tenure, crop_x=10, crop_y=20, crop_width=200)
        cls.entry.profile_picture = cls.media_link
        cls.entry.save()

        cls.entry_no_picture = RosterEntryFactory()

    def test_a_look_from_an_ended_tenure_is_not_shown(self):
        """A handed-over character never shows the last player's upload."""
        entry = RosterEntryFactory()
        old = RosterTenureFactory(roster_entry=entry, end_date=timezone.now())
        entry.profile_picture = TenureMediaFactory(tenure=old, crop_x=0, crop_y=0, crop_width=200)
        entry.save()
        assert MyRosterEntrySerializer(entry).data["profile_picture_url"] is None

    def test_primary_persona_id_none_when_missing(self):
        """primary_persona_id is None if the sheet has no PRIMARY persona."""
        # Build a sheet without the post_generation PRIMARY persona
        entry = RosterEntryFactory(character_sheet__primary_persona=False)
        data = MyRosterEntrySerializer(entry).data
        assert data["primary_persona_id"] is None


class RosterApplicationCreateSerializerTestCase(TestCase):
    """Test the roster application serializer"""

    @contextmanager
    def suppress_email_logs(self):
        """Context manager to suppress email service logging during tests"""
        email_logger = logging.getLogger("world.roster.email_service")
        original_level = email_logger.level
        email_logger.setLevel(logging.ERROR)
        try:
            yield
        finally:
            email_logger.setLevel(original_level)

    def setUp(self):
        """Set up test data for each test"""
        self.player_data = PlayerDataFactory()
        self.staff_data = PlayerDataFactory(account__is_staff=True)
        self.character = CharacterSheetFactory().character
        self.roster_entry = RosterEntryFactory(character_sheet__character=self.character)

    def test_create_valid_application(self):
        """Test creating a valid application"""
        from world.roster.serializers import RosterApplicationCreateSerializer

        with self.suppress_email_logs():
            # Create serializer with mock request context
            class MockRequest:
                def __init__(self, user):
                    self.user = user

            class MockUser:
                def __init__(self, player_data):
                    self.player_data = player_data

            request = MockRequest(MockUser(self.player_data))

            serializer = RosterApplicationCreateSerializer(
                data={
                    "character_id": self.character.id,
                    "application_text": (
                        "I want to play this character because they're fascinating "
                        "with complex motivations and rich backstory "
                        "that I'd love to explore."
                    ),
                },
                context={"request": request},
            )

            assert serializer.is_valid(), f"Serializer errors: {serializer.errors}"
            app = serializer.save()

        assert app is not None
        assert app.status == ApplicationStatus.PENDING
        assert app.player_data == self.player_data
        assert app.character == self.character.sheet_data

        # #3265: to_representation must resolve character_name through
        # CharacterSheet -> ObjectDB (character FK is a CharacterSheet since
        # #2608), not read db_key directly off the sheet.
        assert serializer.data["character_name"] == self.character.db_key


class ApplyingOffTheRosterTests(TestCase):
    """The apply page takes a roster entry, so only a direct caller can meet this refusal."""

    def test_a_character_without_a_roster_entry_is_refused(self) -> None:
        from types import SimpleNamespace

        from world.roster.models.choices import ValidationMessages
        from world.roster.serializers import RosterApplicationCreateSerializer

        user = SimpleNamespace(player_data=PlayerDataFactory())
        unlisted = CharacterSheetFactory().character
        serializer = RosterApplicationCreateSerializer(
            data={
                "character_id": unlisted.pk,
                "application_text": "x" * 60,
            },
            context={"request": SimpleNamespace(user=user)},
        )
        assert not serializer.is_valid()
        assert ValidationMessages.CHARACTER_NOT_ON_ROSTER in str(serializer.errors)
