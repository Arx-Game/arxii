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
    CharacterFactory,
    PlayerDataFactory,
    RosterEntryFactory,
    RosterTenureFactory,
    TenureMediaFactory,
)
from world.roster.models import ApplicationStatus, RosterApplication
from world.roster.models.choices import RosterType
from world.roster.serializers import MyRosterEntrySerializer, RosterEntrySerializer


class CharacterSerializerCovenantTestCase(TestCase):
    """The covenant identity summary on CharacterSerializer (#1446)."""

    def setUp(self):
        self.character = CharacterSheetFactory().character

    def test_covenant_null_when_no_active_role(self):
        from world.character_sheets.factories import CharacterSheetFactory
        from world.roster.serializers import CharacterSerializer

        CharacterSheetFactory(character=self.character)

        data = CharacterSerializer(instance=self.character).data

        assert data["covenant"] is None

    def test_covenant_summary_from_active_durance_role(self):
        from world.character_sheets.factories import CharacterSheetFactory
        from world.covenants.factories import CharacterCovenantRoleFactory
        from world.roster.serializers import CharacterSerializer

        sheet = CharacterSheetFactory(character=self.character)
        role = CharacterCovenantRoleFactory(character_sheet=sheet)

        data = CharacterSerializer(instance=self.character).data

        assert data["covenant"] == {
            "id": role.covenant.pk,
            "name": role.covenant.name,
            "role": role.covenant_role.name,
        }

    def test_covenant_ignores_departed_roles(self):
        from world.character_sheets.factories import CharacterSheetFactory
        from world.covenants.factories import CharacterCovenantRoleFactory
        from world.roster.serializers import CharacterSerializer

        sheet = CharacterSheetFactory(character=self.character)
        CharacterCovenantRoleFactory(character_sheet=sheet, left_at=timezone.now())

        data = CharacterSerializer(instance=self.character).data

        assert data["covenant"] is None

    def test_covenant_prefers_the_engaged_row_only_for_the_owner_and_staff(self):
        """Two active DURANCE roles: which is engaged is the body as it is now, so staff read
        the engaged one (#1446) and anybody else reads the first sworn (#5403)."""
        from django.test import RequestFactory

        from evennia_extensions.factories import AccountFactory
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

    def test_covenant_null_when_only_active_role_is_non_durance(self):
        """A non-DURANCE (e.g. BATTLE) active role must not surface as the identity covenant."""
        from world.character_sheets.factories import CharacterSheetFactory
        from world.covenants.constants import CovenantType
        from world.covenants.factories import (
            CharacterCovenantRoleFactory,
            CovenantFactory,
            CovenantRoleFactory,
        )
        from world.roster.serializers import CharacterSerializer

        sheet = CharacterSheetFactory(character=self.character)
        battle_covenant = CovenantFactory(covenant_type=CovenantType.BATTLE)
        battle_role = CovenantRoleFactory(covenant_type=CovenantType.BATTLE)
        CharacterCovenantRoleFactory(
            character_sheet=sheet, covenant=battle_covenant, covenant_role=battle_role
        )

        data = CharacterSerializer(instance=self.character).data

        assert data["covenant"] is None


class CharacterSerializerTestCase(TestCase):
    """Test the CharacterSerializer, including species field."""

    def setUp(self):
        """Set up test data."""
        from world.species.models import Species

        self.character = CharacterSheetFactory().character
        # Use existing species from data migration, or create a test-specific one
        self.species, _ = Species.objects.get_or_create(
            name="Human",
            defaults={"description": "A human species"},
        )

        # Create a subspecies (species with parent)
        self.subspecies, _ = Species.objects.get_or_create(
            name="TestSubspecies",
            defaults={
                "description": "A test subspecies",
                "parent": self.species,
            },
        )

    def test_race_serialization_with_species_and_subspecies(self):
        """Test that race field includes species data with parent info."""
        from world.roster.serializers import CharacterSerializer

        # Create character sheet with subspecies
        sheet = self.character.sheet_data
        sheet.species = self.subspecies
        sheet.save(update_fields=["species"])

        serializer = CharacterSerializer(instance=self.character)
        data = serializer.data

        # Check race field structure (species with parent)
        assert data["race"] is not None
        assert "species" in data["race"]

        # Check species data
        species_data = data["race"]["species"]
        assert species_data["id"] == self.subspecies.id
        assert species_data["name"] == self.subspecies.name

    def test_race_serialization_with_species_only(self):
        """Test that race field works with species that has no parent."""
        from world.roster.serializers import CharacterSerializer

        # Create character sheet with top-level species (no parent)
        sheet = self.character.sheet_data
        sheet.species = self.species
        sheet.save(update_fields=["species"])

        serializer = CharacterSerializer(instance=self.character)
        data = serializer.data

        # Check race field structure
        assert data["race"] is not None
        assert "species" in data["race"]

        # Check species data
        species_data = data["race"]["species"]
        assert species_data["name"] == self.species.name

    def test_all_character_serializer_fields_with_populated_data(self):
        """
        Test CharacterSerializer fields with populated data for serialization errors.
        """
        from world.character_sheets.factories import (
            CharacterSheetFactory,
            GenderFactory,
            ObjectDisplayDataFactory,
        )
        from world.roster.serializers import CharacterSerializer

        # Create character with comprehensive data
        character = CharacterFactory(db_key="TestCharacter")

        # Create gender for the test
        gender = GenderFactory(key="female", display_name="Female")

        # Create sheet with all item_data fields populated
        CharacterSheetFactory(
            character=character,
            matured_years=28,
            withered_years=0,
            gender=gender,
            species=self.species,
            concept="A skilled warrior-diplomat",
            # family is a FK to roster.Family - leave as None
            vocation="Knight-Captain",
            social_rank=7,
            background=("Born to nobility, trained in both combat and diplomacy from a young age."),
        )

        # Create display data
        ObjectDisplayDataFactory(
            object=character,
            longname="Dame TestCharacter the Bold",
        )

        # Test serialization of ALL fields
        serializer = CharacterSerializer(instance=character)
        data = serializer.data

        # Verify all field types and values
        assert isinstance(data, dict)

        # Basic fields
        assert data["id"] == character.id
        assert data["name"] == "TestCharacter"

        # item_data sourced fields - these are the ones that could cause issubclass
        # errors
        assert data["age"] == 28
        assert data["gender"] == "Female"  # Returns display_name via handler
        assert data["concept"] == "A skilled warrior-diplomat"
        assert data["family"] == ""  # FK field is None, handler returns ""
        assert data["vocation"] == "Knight-Captain"
        assert data["social_rank"] == 7
        background_text = "Born to nobility, trained in both combat and diplomacy from a young age."
        assert data["background"] == background_text

        # SerializerMethodField fields
        assert data["race"] is not None
        assert data["char_class"] is None  # Placeholder
        assert data["level"] is None  # Placeholder

        # Default list fields
        assert data["relationships"] == []

        # Verify race field structure
        race_data = data["race"]
        assert "species" in race_data
        assert race_data["species"]["name"] == self.species.name

    def test_character_serializer_with_missing_sheet_data(self):
        """Test CharacterSerializer handles missing/empty sheet data gracefully."""
        from world.roster.serializers import CharacterSerializer

        # Create character without explicit sheet data (will get defaults)
        character = CharacterFactory()

        # Should not raise any errors during serialization
        serializer = CharacterSerializer(instance=character)
        data = serializer.data

        # Should return reasonable defaults
        assert isinstance(data, dict)
        assert data["name"] == character.db_key
        assert isinstance(data["age"], int)  # Should get default age
        assert isinstance(data["gender"], str)  # Should get empty string for no gender
        assert data["concept"] == ""
        assert data["family"] == ""
        assert data["vocation"] == ""
        assert isinstance(data["social_rank"], int)  # Should get default
        assert data["background"] == ""
        assert data["relationships"] == []

        # Race should return empty structure with species key
        assert data["race"] is not None
        assert data["race"]["species"] is None

    def test_race_serialization_no_sheet_data(self):
        """Race field returns empty structure with default sheet."""
        from world.roster.serializers import CharacterSerializer

        # Create a character - it will have a default sheet but no species
        fresh_character = CharacterFactory()

        serializer = CharacterSerializer(instance=fresh_character)
        data = serializer.data

        # Should return structure with None values
        assert data["race"] is not None
        assert data["race"]["species"] is None

    def test_race_serialization_no_species_data(self):
        """Test that race field returns empty structure when sheet has no species."""
        from world.character_sheets.factories import CharacterSheetFactory
        from world.roster.serializers import CharacterSerializer

        # Create character sheet without species
        CharacterSheetFactory(character=self.character, species=None)

        serializer = CharacterSerializer(instance=self.character)
        data = serializer.data

        # Check race field structure
        assert data["race"] is not None
        assert data["race"]["species"] is None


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

    def test_application_validation_scenarios(self):
        """Test all scenarios where applications should be rejected"""
        test_cases = [
            {
                "name": "character without roster entry",
                "setup": lambda: CharacterFactory(),
                "character_attr": "setup_result",
                "expected_message": "Character is not on the roster",
            },
            {
                "name": "character already being played",
                "setup": lambda: RosterTenureFactory(
                    roster_entry=self.roster_entry,
                    player_data=self.staff_data,
                    player_number=1,
                    start_date=timezone.now(),
                    applied_date=timezone.now(),
                    approved_date=timezone.now(),
                    approved_by=self.staff_data,
                ),
                "character_attr": "character",
                "expected_message": "Character is already being played",
            },
            {
                "name": "duplicate pending application",
                "setup": lambda: RosterApplication.objects.create(
                    player_data=self.player_data,
                    character=self.character.sheet_data,
                    application_text="First application",
                ),
                "character_attr": "character",
                "expected_message": ("You already have a pending application for this character"),
            },
            {
                "name": "player already playing character",
                "setup": lambda: RosterTenureFactory(
                    roster_entry=self.roster_entry,
                    player_data=self.player_data,
                    player_number=1,
                    start_date=timezone.now(),
                    applied_date=timezone.now(),
                    approved_date=timezone.now(),
                    approved_by=self.staff_data,
                ),
                "character_attr": "character",
                "expected_message": "You are already playing this character",
            },
            {
                "name": "roster not accepting applications",
                # Name the shelf: roster_type is the get_or_create key, so a bare
                # roster__allow_applications=False would be discarded onto Active.
                "setup": lambda: RosterEntryFactory(
                    roster__roster_type=RosterType.RESTRICTED,
                    roster__allow_applications=False,
                ).character_sheet.character,
                "character_attr": "setup_result",
                "expected_message": "Player not allowed to apply to this roster type",
            },
        ]

        for case in test_cases:
            with self.subTest(scenario=case["name"]):
                # Clean up any existing applications/tenures for fresh test
                RosterApplication.objects.filter(player_data=self.player_data).delete()
                RosterTenureFactory._meta.model.objects.filter(
                    roster_entry__character_sheet__character=self.character,
                ).delete()

                # Run setup
                setup_result = case["setup"]()

                # Get the character to test with
                if case["character_attr"] == "setup_result":
                    test_character = setup_result
                else:
                    test_character = getattr(self, case["character_attr"])

                # Attempt to create application using serializer
                from world.roster.serializers import RosterApplicationCreateSerializer

                class MockRequest:
                    def __init__(self, user):
                        self.user = user

                class MockUser:
                    def __init__(self, player_data):
                        self.player_data = player_data

                request = MockRequest(MockUser(self.player_data))

                serializer = RosterApplicationCreateSerializer(
                    data={
                        "character_id": test_character.id,
                        "application_text": (
                            "This is a test application with enough text to meet "
                            "the minimum length requirement for applications."
                        ),
                    },
                    context={"request": request},
                )

                # Verify rejection. This assert must stay inside the subTest —
                # dedented to the outer level it only ever checked the final case.
                assert not serializer.is_valid(), f"Expected validation failure for {case['name']}"


class RosterEntrySerializerTestCase(TestCase):
    """Test the roster entry serializer."""

    def setUp(self):
        """Create a roster entry for testing."""
        self.entry = RosterEntryFactory()

        # Populate sheet data
        sheet = self.entry.character_sheet.character.item_data._get_sheet()
        sheet.quote = "Honor above all"
        sheet.save()

        display = self.entry.character_sheet.character.item_data._get_display_data()
        display.longname = "Sir TestChar the Bold"
        display.permanent_description = "A stalwart knight"
        display.save()

    def _serialize(self, request_user):
        """Helper to serialize with a mock request."""

        class MockRequest:
            user = request_user

        return RosterEntrySerializer(
            self.entry,
            context={"request": MockRequest()},
        ).data

    def test_includes_fullname_quote_description(self):
        """Serializer exposes additional character fields."""

        data = self._serialize(AccountFactory())

        assert data["fullname"] == "Sir TestChar the Bold"
        assert data["quote"] == "Honor above all"
        assert data["description"] == "A stalwart knight"

    def test_can_apply_logic(self):
        """can_apply requires auth and available entry."""

        auth_user = AccountFactory()
        anon_user = type("User", (), {"is_authenticated": False})()

        # Authenticated user, entry accepts applications
        data = self._serialize(auth_user)
        assert data["can_apply"]

        # Unauthenticated user
        data = self._serialize(anon_user)
        assert not data["can_apply"]

        # Entry no longer accepts applications
        # Saving the tenure clears the entry's cached tenures (#5206), so no manual reset.
        RosterTenureFactory(roster_entry=self.entry)
        data = self._serialize(auth_user)
        assert not data["can_apply"]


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

    def test_profile_picture_url_is_the_worn_looks_crop(self):
        """profile_picture_url is the worn look's cropped URL (#4151)."""
        data = MyRosterEntrySerializer(self.entry).data

        assert "c_crop,x_10,y_20,w_200,h_250" in data["profile_picture_url"]

    def test_a_look_from_an_ended_tenure_is_not_shown(self):
        """A handed-over character never shows the last player's upload."""
        entry = RosterEntryFactory()
        old = RosterTenureFactory(roster_entry=entry, end_date=timezone.now())
        entry.profile_picture = TenureMediaFactory(tenure=old, crop_x=0, crop_y=0, crop_width=200)
        entry.save()
        assert MyRosterEntrySerializer(entry).data["profile_picture_url"] is None

    def test_profile_picture_url_none_when_not_set(self):
        """profile_picture_url is None when no profile picture is assigned."""
        data = MyRosterEntrySerializer(self.entry_no_picture).data

        assert "profile_picture_url" in data
        assert data["profile_picture_url"] is None

    def test_basic_fields_still_present(self):
        """Serializer still includes id and name fields."""
        data = MyRosterEntrySerializer(self.entry).data

        assert "id" in data
        assert data["id"] == self.entry.id
        assert "name" in data
        assert data["name"] == self.entry.character_sheet.character.db_key

    def test_character_id_matches_character_sheet_pk(self):
        """character_id is exposed and equals the underlying character/sheet pk."""
        data = MyRosterEntrySerializer(self.entry).data

        assert "character_id" in data
        # CharacterSheet uses ObjectDB pk as its own pk (primary_key=True),
        # so character_id == character_sheet_id == ObjectDB.id.
        assert data["character_id"] == self.entry.character_sheet.character_id
        assert data["character_id"] == self.entry.character_sheet.pk

    def test_primary_persona_id_returns_pk_when_present(self):
        """primary_persona_id returns the PRIMARY persona's pk."""
        data = MyRosterEntrySerializer(self.entry).data
        # CharacterSheetFactory.post_generation creates a PRIMARY persona.
        primary = self.entry.character_sheet.primary_persona
        assert data["primary_persona_id"] == primary.pk

    def test_primary_persona_id_none_when_missing(self):
        """primary_persona_id is None if the sheet has no PRIMARY persona."""
        # Build a sheet without the post_generation PRIMARY persona
        entry = RosterEntryFactory(character_sheet__primary_persona=False)
        data = MyRosterEntrySerializer(entry).data
        assert data["primary_persona_id"] is None

    def test_active_persona_id_defaults_to_primary(self):
        """active_persona_id falls back to the PRIMARY when no face is worn."""
        data = MyRosterEntrySerializer(self.entry).data
        assert data["active_persona_id"] == self.entry.character_sheet.primary_persona.pk

    def test_active_persona_id_returns_worn_face(self):
        """active_persona_id reflects the durable active_persona when set."""
        from world.scenes.constants import PersonaType
        from world.scenes.factories import PersonaFactory

        entry = RosterEntryFactory()
        sheet = entry.character_sheet
        alt = PersonaFactory(character_sheet=sheet, persona_type=PersonaType.ESTABLISHED)
        sheet.active_persona = alt
        sheet.save(update_fields=["active_persona"])

        data = MyRosterEntrySerializer(entry).data
        assert data["active_persona_id"] == alt.pk

    def test_lifecycle_state_defaults_to_alive(self):
        """#3412 slice 3 task 5 — lifecycle_state exposes the sheet's default."""
        from world.character_sheets.types import LifecycleState

        data = MyRosterEntrySerializer(self.entry).data
        assert data["lifecycle_state"] == LifecycleState.ALIVE

    def test_lifecycle_state_reflects_degraded_state(self):
        """lifecycle_state surfaces a non-ALIVE state (e.g. CAPTURED) unchanged."""
        from world.character_sheets.types import LifecycleState

        entry = RosterEntryFactory()
        sheet = entry.character_sheet
        sheet.lifecycle_state = LifecycleState.CAPTURED
        sheet.save(update_fields=["lifecycle_state"])

        data = MyRosterEntrySerializer(entry).data
        assert data["lifecycle_state"] == LifecycleState.CAPTURED

    def test_character_type_defaults_to_pc(self):
        """#3478 — character_type exposes the account payload's typeclass mapping."""
        data = MyRosterEntrySerializer(self.entry).data
        assert data["character_type"] == "PC"
