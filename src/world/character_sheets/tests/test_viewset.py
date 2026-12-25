"""
Tests for the character sheets API viewset.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase, tag
from django.utils import timezone
from rest_framework.test import APIClient

from evennia_extensions.factories import (
    AccountFactory,
    CharacterFactory,
    RoomProfileFactory,
)
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.character_creation.factories import BeginningsFactory, RealmFactory
from world.character_sheets.factories import (
    CharacterSheetFactory,
    GenderFactory,
    MoodOptionFactory,
    ProfileBeginningsFactory,
)
from world.character_sheets.models import CharacterSheet, Heritage
from world.character_sheets.serializers import (
    _aura_share_entries,
    _build_appearance,
    _build_distinctions,
    _build_goals,
    _build_identity,
    _build_magic,
    _build_path_detail,
    _build_personas,
    _build_profile_picture,
    _build_skills,
    _build_stats,
    _build_story,
    _build_theming,
    get_character_sheet_queryset,
)
from world.character_sheets.types import SheetVisibility
from world.classes.factories import PathFactory
from world.classes.models import PathStage
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.conditions.thumbnail_services import BUILTIN_FACE_PLACEHOLDER_URL
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    MentorBondFactory,
)
from world.covenants.models import MentorBond
from world.distinctions.factories import (
    CharacterDistinctionFactory,
    DistinctionEffectFactory,
    DistinctionFactory,
)
from world.forms.factories import (
    BuildFactory,
    CharacterFormFactory,
    CharacterFormValueFactory,
    FormTraitFactory,
    FormTraitOptionFactory,
)
from world.forms.models import FormType
from world.goals.constants import GoalStatus
from world.goals.factories import CharacterGoalFactory
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import EquippedItemFactory, ItemInstanceFactory
from world.locations.constants import HolderType, LocationParentType, LocationRole
from world.locations.models import LocationTenancy
from world.magic.constants import GlimpseState, GlimpseTagAxis, RitualExecutionKind
from world.magic.factories import (
    AudereThresholdFactory,
    CharacterAuraFactory,
    CharacterGiftFactory,
    CharacterGlimpseTagFactory,
    CharacterResonanceFactory,
    CharacterTechniqueFactory,
    FacetFactory,
    GiftFactory,
    GlimpseTagFactory,
    KnownUltimateFactory,
    MotifFactory,
    MotifResonanceAssociationFactory,
    MotifResonanceFactory,
    MotifResonanceStyleFactory,
    ResonanceFactory,
    RitualCheckConfigFactory,
    RitualFactory,
    TechniqueFactory,
    TechniqueStyleFactory,
    UltimateTechniqueFactory,
    ensure_canonical_affinities,
)
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import ModifierTarget
from world.mechanics.services import create_distinction_modifiers
from world.progression.factories import CharacterPathHistoryFactory
from world.roster.factories import (
    FamilyFactory,
    MediaFactory,
    PlayerDataFactory,
    RosterEntryFactory,
    RosterTenureFactory,
    TenureMediaFactory,
)
from world.roster.models import HiddenCharacterArt
from world.scenes.factories import PersonaFactory
from world.scenes.tests.friend_helpers import befriend
from world.secrets.factories import SecretFactory
from world.skills.factories import (
    CharacterSpecializationValueFactory,
    SkillFactory,
    SkillRatingFactory,
    SpecializationFactory,
)
from world.societies.factories import (
    OrganizationFactory,
    OrganizationMembershipFactory,
    OrganizationReputationFactory,
)
from world.societies.houses.services import create_domain
from world.societies.models import OrganizationMembership
from world.species.factories import SpeciesFactory
from world.tarot.constants import ArcanaType
from world.tarot.models import TarotCard
from world.traits.factories import CharacterTraitValueFactory, StatTraitFactory
from world.traits.models import TraitCategory, TraitType
from world.worship.factories import WorshippedBeingFactory
from world.worship.models import WorshipDeclaration


def _aura_percents(aura: dict) -> dict[str, Decimal]:
    """The aura payload's shares keyed by lower-cased affinity name."""
    return {share["affinity_name"].lower(): share["percent"] for share in aura["shares"]}


class TestCharacterSheetViewSet(TestCase):
    """Tests for CharacterSheetViewSet API endpoints."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create shared test data for all tests in the class."""
        # The first player, who gave the character up: player_number=1
        cls.original_player = PlayerDataFactory()
        cls.roster_entry = RosterEntryFactory()
        # RosterEntryFactory auto-creates a CharacterSheet for the character.
        cls.original_tenure = RosterTenureFactory(
            player_data=cls.original_player,
            roster_entry=cls.roster_entry,
            player_number=1,
            end_date=timezone.now(),
        )

        # Second player who picked up the character: player_number=2
        cls.second_player = PlayerDataFactory()
        cls.second_tenure = RosterTenureFactory(
            player_data=cls.second_player,
            roster_entry=cls.roster_entry,
            player_number=2,
        )

        # Staff user
        cls.staff_account = AccountFactory(is_staff=True)

        # Unrelated user (no tenure on this character)
        cls.other_player = PlayerDataFactory()

    def setUp(self) -> None:
        """Set up the API client for each test."""
        self.client = APIClient()

    def test_retrieve_returns_200_for_valid_entry(self) -> None:
        """GET /api/character-sheets/{id}/ returns 200 for an existing character."""
        self.client.force_authenticate(user=self.original_player.account)
        url = f"/api/character-sheets/{self.roster_entry.character_sheet.character.pk}/"
        response = self.client.get(url)

        assert response.status_code == 200
        assert response.data["id"] == self.roster_entry.character_sheet.character.pk

    def test_retrieve_returns_404_for_nonexistent_entry(self) -> None:
        """GET /api/character-sheets/{id}/ returns 404 for a nonexistent ID."""
        self.client.force_authenticate(user=self.original_player.account)
        url = "/api/character-sheets/999999/"
        response = self.client.get(url)

        assert response.status_code == 404

    @tag("regression")
    def test_a_character_off_the_roster_has_no_page_for_a_player(self) -> None:
        """Regression for #5403. Every page of a character with no roster entry answered 500."""
        url = f"/api/character-sheets/{CharacterSheetFactory().pk}/"
        pages = (
            "",
            "maturation/",
            "profile-text-versions/",
            "stat-points/",
            "xp-ledger/",
            "standoff-profile/",
            "staff-options/",
            "staff-estate-options/",
            "staff-group-options/",
            "staff-magic-options/",
        )

        self.client.force_authenticate(user=self.other_player.account)
        for page in pages:
            with self.subTest(viewer="player", page=page):
                assert self.client.get(url + page).status_code in (403, 404)

        self.client.force_authenticate(user=self.staff_account)
        assert self.client.get(url).status_code == 200
        for page in pages:
            with self.subTest(viewer="staff", page=page):
                assert self.client.get(url + page).status_code < 500

    @tag("regression")
    def test_can_edit_false_for_the_player_who_left(self) -> None:
        """Regression for #5766. The first player kept can_edit after giving the character up."""
        self.client.force_authenticate(user=self.original_player.account)
        url = f"/api/character-sheets/{self.roster_entry.character_sheet.character.pk}/"
        response = self.client.get(url)

        assert response.status_code == 200
        assert response.data["can_edit"] is False

    @tag("regression")
    def test_can_edit_true_for_the_present_player(self) -> None:
        """Regression for #5766. The player who took the character up got can_edit=false."""
        self.client.force_authenticate(user=self.second_player.account)
        url = f"/api/character-sheets/{self.roster_entry.character_sheet.character.pk}/"
        response = self.client.get(url)

        assert response.status_code == 200
        assert response.data["can_edit"] is True

    def test_can_edit_true_for_staff(self) -> None:
        """Staff users get can_edit=true regardless of tenure."""
        self.client.force_authenticate(user=self.staff_account)
        url = f"/api/character-sheets/{self.roster_entry.character_sheet.character.pk}/"
        response = self.client.get(url)

        assert response.status_code == 200
        assert response.data["can_edit"] is True

    def test_can_edit_false_for_unrelated_user(self) -> None:
        """A user with no tenure on the character gets can_edit=false."""
        self.client.force_authenticate(user=self.other_player.account)
        url = f"/api/character-sheets/{self.roster_entry.character_sheet.character.pk}/"
        response = self.client.get(url)

        assert response.status_code == 200
        assert response.data["can_edit"] is False

    def test_unauthenticated_returns_403(self) -> None:
        """Unauthenticated requests are rejected."""
        url = f"/api/character-sheets/{self.roster_entry.character_sheet.character.pk}/"
        response = self.client.get(url)

        assert response.status_code in (401, 403)

    def test_can_edit_false_when_no_tenures_exist(self) -> None:
        """An entry with no tenures returns can_edit=false for any user."""
        empty_entry = RosterEntryFactory()
        # RosterEntryFactory already creates the CharacterSheet.
        self.client.force_authenticate(user=self.original_player.account)
        url = f"/api/character-sheets/{empty_entry.character_sheet.character.pk}/"
        response = self.client.get(url)

        assert response.status_code == 200
        assert response.data["can_edit"] is False


class TestIdentitySection(TestCase):
    """Tests for the identity section of the character sheet API response."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a fully-populated character for identity tests."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="Alaric")

        cls.gender = GenderFactory(key="male", display_name="Male")
        cls.species = SpeciesFactory(name="Human")
        cls.heritage = Heritage.objects.create(name="Normal")
        cls.family = FamilyFactory(name="Valardin")
        cls.tarot_card = TarotCard.objects.create(
            name="The Fool",
            arcana_type=ArcanaType.MAJOR,
            rank=0,
            latin_name="Stultus",
        )
        cls.realm = RealmFactory(name="Arx")
        cls.build = BuildFactory(name="athletic", display_name="Athletic")

        cls.sheet = CharacterSheetFactory(
            character=cls.character,
            matured_years=25,
            withered_years=0,
            concept="Noble warrior",
            quote="Steel before surrender.",
            gender=cls.gender,
            pronoun_subject="he",
            pronoun_object="him",
            pronoun_possessive="his",
            species=cls.species,
            heritage=cls.heritage,
            family=cls.family,
            tarot_card=cls.tarot_card,
            origin_realm=cls.realm,
            build=cls.build,
            true_height_inches=72,
            additional_desc="Tall and broad-shouldered.",
        )

        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        # Create a path history entry
        cls.path = PathFactory(name="Path of Steel")
        cls.path_history = CharacterPathHistoryFactory(
            character=cls.character.sheet_data,
            path=cls.path,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def _get_identity(self) -> dict:
        """Fetch the identity section from the API."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        return response.data["identity"]

    def test_identity_has_all_expected_keys(self) -> None:
        """The identity section contains every specified field."""
        identity = self._get_identity()
        expected_keys = {
            "name",
            "fullname",
            "concept",
            "quote",
            "age",
            "birthday",
            "chronological_age",
            "biological_age",
            "withered_years",
            "gender",
            "pronouns",
            "species",
            "heritage",
            "beginnings",
            "family",
            "tarot_card",
            "origin",
            "path",
            "worship",
            "worship_sincere",
            "mood",
            "vacancy",
        }
        assert set(identity.keys()) == expected_keys

    def test_name_is_character_db_key(self) -> None:
        """name comes from the character's db_key."""
        identity = self._get_identity()
        assert identity["name"] == "Alaric"

    def test_fullname_with_family(self) -> None:
        """fullname is 'FirstName FamilyName' when family exists."""
        identity = self._get_identity()
        assert identity["fullname"] == "Alaric Valardin"

    def test_scalar_fields(self) -> None:
        """age, concept, and quote come directly from the sheet."""
        identity = self._get_identity()
        assert identity["age"] == 25
        assert identity["concept"] == "Noble warrior"
        assert identity["quote"] == "Steel before surrender."

    def test_gender_nested(self) -> None:
        """gender is {id, name} from Gender.display_name."""
        identity = self._get_identity()
        assert identity["gender"] == {"id": self.gender.pk, "name": "Male"}

    def test_pronouns_nested(self) -> None:
        """pronouns contain subject, object, possessive from sheet fields."""
        identity = self._get_identity()
        assert identity["pronouns"] == {
            "subject": "he",
            "object": "him",
            "possessive": "his",
        }

    def test_species_nested(self) -> None:
        """species is {id, name}."""
        identity = self._get_identity()
        assert identity["species"] == {"id": self.species.pk, "name": "Human"}

    def test_heritage_nested(self) -> None:
        """heritage is {id, name}."""
        identity = self._get_identity()
        assert identity["heritage"] == {"id": self.heritage.pk, "name": "Normal"}

    def test_family_nested(self) -> None:
        """family is {id, name} when present."""
        identity = self._get_identity()
        assert identity["family"] == {"id": self.family.pk, "name": "Valardin"}

    def test_tarot_card_nested(self) -> None:
        """tarot_card is {id, name} when present."""
        identity = self._get_identity()
        assert identity["tarot_card"] == {"id": self.tarot_card.pk, "name": "The Fool"}

    def test_origin_nested(self) -> None:
        """origin is {id, name} from origin_realm."""
        identity = self._get_identity()
        assert identity["origin"] == {"id": self.realm.pk, "name": "Arx"}

    def test_beginnings_are_not_the_origin_realm(self) -> None:
        """beginnings and origin are different fields and must not be interchangeable.

        Regression (#3898 review): the sheet's "Beginning" row was bound to ``origin``,
        which is ``Profile.origin_realm`` — the realm a character is FROM, not the
        Beginnings archetype they hold. Both are asserted here against distinctly-named
        rows so a later refactor cannot silently re-point one at the other.
        """
        beginnings = BeginningsFactory(name="A Caretaker of Arx")
        ProfileBeginningsFactory(profile=self.sheet.true_profile, beginnings=beginnings)
        identity = self._get_identity()
        assert identity["beginnings"] == [{"id": beginnings.pk, "name": "A Caretaker of Arx"}]
        assert identity["origin"] == {"id": self.realm.pk, "name": "Arx"}

    def test_beginnings_empty_when_none_held(self) -> None:
        """beginnings is an empty list, not null, for a character holding none."""
        identity = self._get_identity()
        assert identity["beginnings"] == []

    def test_path_nested(self) -> None:
        """path is {id, name} from latest CharacterPathHistory."""
        identity = self._get_identity()
        assert identity["path"] == {"id": self.path.pk, "name": "Path of Steel"}


class TestIdentityNullableFields(TestCase):
    """Tests for nullable/optional fields in the identity section."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a minimal character with nullable fields left null."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="Orphan")

        cls.sheet = CharacterSheetFactory(
            character=cls.character,
            family=None,
            tarot_card=None,
            origin_realm=None,
            gender=None,
            species=None,
            heritage=None,
        )

        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def _get_identity(self) -> dict:
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        return response.data["identity"]

    def test_fullname_without_family(self) -> None:
        """Without a family, fullname equals the character name."""
        identity = self._get_identity()
        assert identity["fullname"] == "Orphan"

    def test_family_null(self) -> None:
        """family is null when character has no family."""
        identity = self._get_identity()
        assert identity["family"] is None

    def test_tarot_card_null(self) -> None:
        """tarot_card is null when not set."""
        identity = self._get_identity()
        assert identity["tarot_card"] is None

    def test_origin_null(self) -> None:
        """origin is null when origin_realm is not set."""
        identity = self._get_identity()
        assert identity["origin"] is None

    def test_path_null_when_no_history(self) -> None:
        """path is null when no CharacterPathHistory exists."""
        identity = self._get_identity()
        assert identity["path"] is None

    def test_gender_null(self) -> None:
        """gender is null when not set."""
        identity = self._get_identity()
        assert identity["gender"] is None

    def test_species_null(self) -> None:
        """species is null when not set."""
        identity = self._get_identity()
        assert identity["species"] is None

    def test_heritage_null(self) -> None:
        """heritage is null when not set."""
        identity = self._get_identity()
        assert identity["heritage"] is None


class TestAppearanceSection(TestCase):
    """Tests for the appearance section of the character sheet API response."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character with appearance data and form traits."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="Zara")
        cls.build = BuildFactory(name="slender", display_name="Slender")

        cls.sheet = CharacterSheetFactory(
            character=cls.character,
            true_height_inches=65,
            build=cls.build,
            additional_desc="Lithe and graceful.",
        )

        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        # Create TRUE form with trait values
        cls.true_form = CharacterFormFactory(
            character=cls.sheet,
            form_type=FormType.TRUE,
        )
        hair_trait = FormTraitFactory(name="hair_color", display_name="Hair Color")
        hair_option = FormTraitOptionFactory(trait=hair_trait, name="black", display_name="Black")
        eye_trait = FormTraitFactory(name="eye_color", display_name="Eye Color")
        eye_option = FormTraitOptionFactory(trait=eye_trait, name="green", display_name="Green")
        CharacterFormValueFactory(form=cls.true_form, trait=hair_trait, option=hair_option)
        CharacterFormValueFactory(form=cls.true_form, trait=eye_trait, option=eye_option)

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def _get_appearance(self) -> dict:
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        return response.data["appearance"]

    def test_appearance_has_all_expected_keys(self) -> None:
        """The appearance section contains every specified field."""
        appearance = self._get_appearance()
        expected_keys = {
            "height_inches",
            "height_band",
            "build",
            "description",
            "form_traits",
            "striking_features",
            "unknown_lines",
        }
        assert set(appearance.keys()) == expected_keys

    def test_height_inches(self) -> None:
        """height_inches comes from true_height_inches."""
        appearance = self._get_appearance()
        assert appearance["height_inches"] == 65

    def test_build_nested(self) -> None:
        """build is {id, name} from Build.display_name."""
        appearance = self._get_appearance()
        assert appearance["build"] == {"id": self.build.pk, "name": "Slender"}

    def test_description(self) -> None:
        """description comes from additional_desc."""
        appearance = self._get_appearance()
        assert appearance["description"] == "Lithe and graceful."

    def test_form_traits_content(self) -> None:
        """form_traits lists trait/value pairs from the TRUE form."""
        appearance = self._get_appearance()
        traits = appearance["form_traits"]
        assert len(traits) == 2
        trait_map = {t["trait"]: t["value"] for t in traits}
        assert trait_map["Hair Color"] == "Black"
        assert trait_map["Eye Color"] == "Green"

    def test_form_traits_show_active_persona_descriptor(self) -> None:
        """A descriptor on the active persona follows the value in brackets (#5283)."""
        from world.forms.factories import PersonaTraitDescriptorFactory
        from world.forms.models import FormTrait

        PersonaTraitDescriptorFactory(
            persona=self.sheet.primary_persona,
            trait=FormTrait.objects.get(name="hair_color"),
            text="Crimson",
        )

        trait_map = {t["trait"]: t["value"] for t in self._get_appearance()["form_traits"]}
        assert trait_map["Hair Color"] == "Black (Crimson)"  # the value, then the words
        assert trait_map["Eye Color"] == "Green"  # no descriptor: the value alone

    def test_striking_features_list_each_feature_with_its_quality_words(self) -> None:
        """The block reads one line per feature, for the owner (#5283)."""
        from world.forms.constants import StrikingQuality
        from world.forms.models import FormTrait
        from world.forms.services.striking import add_striking_feature
        from world.forms.tests.test_striking import make_quality_targets

        make_quality_targets()
        eyes = FormTrait.objects.get(name="eye_color")
        add_striking_feature(self.sheet, quality=StrikingQuality.MENACING, trait=eyes)
        add_striking_feature(self.sheet, quality=StrikingQuality.ALLURING, trait=eyes)

        assert self._get_appearance()["striking_features"] == [
            {"feature": "Eye Color", "qualities": ["Alluring", "Menacing"]}
        ]

    def test_striking_features_are_withheld_behind_a_mask(self) -> None:
        """A viewer shown a mask does not read the real body's striking features."""
        from world.forms.constants import StrikingQuality
        from world.forms.models import FormTrait
        from world.forms.services.striking import add_striking_feature
        from world.forms.tests.test_striking import make_quality_targets

        make_quality_targets()
        eyes = FormTrait.objects.get(name="eye_color")
        add_striking_feature(self.sheet, quality=StrikingQuality.MENACING, trait=eyes)

        hidden = _build_appearance(self.sheet, reveal_identity=False, privileged=False)
        shown = _build_appearance(self.sheet, reveal_identity=True, privileged=False)
        assert hidden["striking_features"] == []
        assert shown["striking_features"] == [{"feature": "Eye Color", "qualities": ["Menacing"]}]


class TestAppearanceNoTrueForm(TestCase):
    """Tests for appearance section when no TRUE form exists."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character without a TRUE form."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="Blank")

        cls.sheet = CharacterSheetFactory(
            character=cls.character,
            true_height_inches=None,
            build=None,
            additional_desc="",
        )

        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def _get_appearance(self) -> dict:
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        return response.data["appearance"]

    def test_form_traits_empty_when_no_true_form(self) -> None:
        """form_traits is an empty list when no TRUE form exists."""
        appearance = self._get_appearance()
        assert appearance["form_traits"] == []

    def test_height_inches_null(self) -> None:
        """height_inches is null when not set."""
        appearance = self._get_appearance()
        assert appearance["height_inches"] is None

    def test_build_null(self) -> None:
        """build is null when not set."""
        appearance = self._get_appearance()
        assert appearance["build"] is None

    def test_description_empty(self) -> None:
        """description is an empty string when not set."""
        appearance = self._get_appearance()
        assert appearance["description"] == ""


class TestStatsSection(TestCase):
    """Tests for the stats section of the character sheet API response."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character with stat trait values."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="StatChar")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        # Create stat traits and values
        cls.strength_trait = StatTraitFactory(name="strength", category=TraitCategory.PHYSICAL)
        cls.agility_trait = StatTraitFactory(name="agility", category=TraitCategory.PHYSICAL)
        CharacterTraitValueFactory(
            character=cls.character.sheet_data, trait=cls.strength_trait, value=30
        )
        CharacterTraitValueFactory(
            character=cls.character.sheet_data, trait=cls.agility_trait, value=40
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def _get_stats(self) -> dict:
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        return response.data["stats"]

    def test_stats_contains_expected_values(self) -> None:
        """Stats section maps stat names to their stored values (ADR-5091)."""
        stats = self._get_stats()
        assert stats["strength"] == 30
        assert stats["agility"] == 40

    def test_stats_only_contains_stat_traits(self) -> None:
        """Stats section only contains traits with trait_type='stat', not skills."""
        stats = self._get_stats()
        assert len(stats) == 2


class TestStatsEmpty(TestCase):
    """Tests for the stats section when no stats exist."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character with no stat values."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="NoStats")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def test_stats_empty_dict_when_no_stats(self) -> None:
        """Stats section is an empty dict when no stat values exist."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        assert response.data["stats"] == {}


class TestSkillsSection(TestCase):
    """Tests for the skills section of the character sheet API response."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character with skills and specializations."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="SkillChar")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        # Create a skill with a specialization
        cls.melee_skill = SkillFactory(name="Melee", category=TraitCategory.COMBAT)
        cls.swords_spec = SpecializationFactory(name="Swords", parent_skill=cls.melee_skill)
        SkillRatingFactory(character=cls.character.sheet_data, skill=cls.melee_skill, value=30)
        CharacterSpecializationValueFactory(
            character=cls.character.sheet_data, specialization=cls.swords_spec, value=10
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def _get_skills(self) -> list:
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        return response.data["skills"]

    def test_skills_contains_skill_entry(self) -> None:
        """Skills section contains the character's skill."""
        skills = self._get_skills()
        assert len(skills) == 1

    def test_skill_entry_structure(self) -> None:
        """Each skill entry has {skill, value, modifier, at_boundary, specializations}."""
        skills = self._get_skills()
        entry = skills[0]
        assert set(entry.keys()) == {"skill", "value", "modifier", "at_boundary", "specializations"}
        assert set(entry["skill"].keys()) == {"id", "name", "category"}
        assert entry["modifier"] == 0

    def test_a_skill_bonus_shows_the_number_a_roll_uses(self) -> None:
        """A distinction's +10 on the skill reads 40 with a modifier of 10; the stored 30
        still decides the XP gate (#4820)."""
        target = ModifierTargetFactory(
            category=ModifierCategoryFactory(name="stat"),
            name="melee",
            target_trait=self.melee_skill,
        )
        sailor = DistinctionFactory(name="Old Hand", slug="old-hand", cost_per_rank=0)
        DistinctionEffectFactory(distinction=sailor, target=target, value_per_rank=10)
        held = CharacterDistinctionFactory(character=self.character.sheet_data, distinction=sailor)
        create_distinction_modifiers(held)
        (entry,) = self._get_skills()
        assert (entry["value"], entry["modifier"], entry["at_boundary"]) == (40, 10, False)

    def test_skill_entry_values(self) -> None:
        """Skill entry contains correct id, name, category, and value."""
        skills = self._get_skills()
        entry = skills[0]
        assert entry["skill"]["id"] == self.melee_skill.pk
        assert entry["skill"]["name"] == "Melee"
        assert entry["skill"]["category"] == TraitCategory.COMBAT
        assert entry["value"] == 30
        assert entry["at_boundary"] is False

    def test_skill_entry_at_boundary_true_when_gated(self) -> None:
        """A skill parked at an XP boundary (19/29/39/49) reports at_boundary=True (#2115)."""
        gated_skill = SkillFactory(name="Gated Skill", category=TraitCategory.COMBAT)
        SkillRatingFactory(character=self.character.sheet_data, skill=gated_skill, value=29)

        skills = self._get_skills()
        entry = next(e for e in skills if e["skill"]["id"] == gated_skill.pk)
        assert entry["at_boundary"] is True

    def test_skill_specializations(self) -> None:
        """Skill entry contains nested specializations with id, name, value."""
        skills = self._get_skills()
        entry = skills[0]
        specs = entry["specializations"]
        assert len(specs) == 1
        assert specs[0]["id"] == self.swords_spec.pk
        assert specs[0]["name"] == "Swords"
        assert specs[0]["value"] == 10


class TestSkillsEmpty(TestCase):
    """Tests for the skills section when no skills exist."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character with no skill values."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="NoSkills")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def test_skills_empty_list_when_no_skills(self) -> None:
        """Skills section is an empty list when no skill values exist."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        assert response.data["skills"] == []


class TestPathDetailSection(TestCase):
    """Tests for the top-level path detail section of the character sheet."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character with multiple path history entries."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="PathWalker")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        # Create two paths at different stages
        cls.prospect_path = PathFactory(
            name="Path of Steel",
            stage=PathStage.PROSPECT,
        )
        cls.potential_path = PathFactory(
            name="Vanguard",
            stage=PathStage.POTENTIAL,
        )

        # Create history entries (potential is later/higher stage)
        cls.history_1 = CharacterPathHistoryFactory(
            character=cls.character.sheet_data,
            path=cls.prospect_path,
        )
        cls.history_2 = CharacterPathHistoryFactory(
            character=cls.character.sheet_data,
            path=cls.potential_path,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def _get_path(self) -> dict | None:
        """Fetch the path section from the API."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        return response.data["path"]

    def test_path_not_none_when_history_exists(self) -> None:
        """Path section is not null when path history exists."""
        path = self._get_path()
        assert path is not None

    def test_path_has_expected_keys(self) -> None:
        """Path section contains id, name, stage, tier, and history."""
        path = self._get_path()
        expected_keys = {"id", "name", "stage", "tier", "history"}
        assert set(path.keys()) == expected_keys

    def test_path_shows_latest_path(self) -> None:
        """Path section shows the most recent (highest stage) path as current.

        The prefetch orders by ``-selected_at`` so the newest entry is first.
        With auto_now_add, the second-created entry (Vanguard) is newest.
        """
        path = self._get_path()
        assert path["name"] == "Vanguard"
        assert path["id"] == self.potential_path.pk

    def test_path_stage_and_tier(self) -> None:
        """Path section includes stage number and human-readable tier label."""
        path = self._get_path()
        assert path["stage"] == PathStage.POTENTIAL
        assert path["tier"] == "Potential"

    def test_path_history_list(self) -> None:
        """History contains entries for all paths with path, stage, tier, date."""
        path = self._get_path()
        history = path["history"]
        assert len(history) == 2
        # Each entry should have the expected keys
        for entry in history:
            assert set(entry.keys()) == {"path", "stage", "tier", "date"}

    def test_path_history_entry_values(self) -> None:
        """History entries contain correct path names and stage info."""
        path = self._get_path()
        history = path["history"]
        names = {entry["path"] for entry in history}
        assert "Path of Steel" in names
        assert "Vanguard" in names


class TestPathDetailNull(TestCase):
    """Tests for the path section when no path history exists."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character with no path history."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="NoPath")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def test_path_is_null_when_no_history(self) -> None:
        """Path section is null when no CharacterPathHistory entries exist."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        assert response.data["path"] is None


class TestDistinctionsSection(TestCase):
    """Tests for the distinctions section of the character sheet."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character with distinctions."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="DistChar")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        # Create distinctions
        cls.distinction_a = DistinctionFactory(name="Misbegotten")
        cls.distinction_b = DistinctionFactory(name="Strong Arm", max_rank=3)

        cls.cd_a = CharacterDistinctionFactory(
            character=cls.character.sheet_data,
            distinction=cls.distinction_a,
            rank=1,
            notes="Born outside the compact.",
        )
        cls.cd_b = CharacterDistinctionFactory(
            character=cls.character.sheet_data,
            distinction=cls.distinction_b,
            rank=2,
            notes="",
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def _get_distinctions(self) -> list:
        """Fetch the distinctions section from the API."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        return response.data["distinctions"]

    def test_distinctions_returns_correct_count(self) -> None:
        """Distinctions section returns all character distinctions."""
        distinctions = self._get_distinctions()
        assert len(distinctions) == 2

    def test_distinction_entry_keys(self) -> None:
        """Each entry has id, name, rank, notes, is_secret, is_from_glimpse, is_cover
        (#4872)."""
        distinctions = self._get_distinctions()
        for entry in distinctions:
            assert set(entry.keys()) == {
                "id",
                "name",
                "rank",
                "notes",
                "is_secret",
                "is_from_glimpse",
                "is_cover",
            }

    def test_distinction_entry_values(self) -> None:
        """Distinction entries contain correct values from the models."""
        distinctions = self._get_distinctions()
        by_name = {d["name"]: d for d in distinctions}

        misbegotten = by_name["Misbegotten"]
        assert misbegotten["id"] == self.cd_a.pk
        assert misbegotten["rank"] == 1
        assert misbegotten["notes"] == "Born outside the compact."
        assert misbegotten["is_from_glimpse"] is False

        strong_arm = by_name["Strong Arm"]
        assert strong_arm["id"] == self.cd_b.pk
        assert strong_arm["rank"] == 2
        assert strong_arm["notes"] == ""
        assert strong_arm["is_from_glimpse"] is False

    def test_a_card_gained_or_lost_in_play_shows_on_the_next_read(self) -> None:
        """The sheet lists the cards the character holds now, not the ones it first read.

        The sheet is identity-mapped, so the list it reads lives on one shared object.
        Before #5292 a prefetch wrote that list onto a plain attribute nothing cleared:
        a card given in play (a Glimpse answer's, a GM's award) did not appear on the
        sheet, and a removed one stayed, for as long as the server kept the sheet.
        """
        from world.distinctions.services import delete_character_distinction, grant_distinction
        from world.distinctions.types import DistinctionOrigin

        before = [row["name"] for row in self._get_distinctions()]
        gained = grant_distinction(
            self.character.sheet_data,
            DistinctionFactory(name="Wonderstruck"),
            origin=DistinctionOrigin.GAMEPLAY,
        )
        after = [row["name"] for row in self._get_distinctions()]
        delete_character_distinction(gained)
        removed = [row["name"] for row in self._get_distinctions()]

        assert sorted(before) == ["Misbegotten", "Strong Arm"]
        assert sorted(after) == ["Misbegotten", "Strong Arm", "Wonderstruck"]
        assert sorted(removed) == ["Misbegotten", "Strong Arm"]

    def test_distinction_entry_is_from_glimpse_true_when_linked(self) -> None:
        """A distinction linked via CharacterDistinction.from_glimpse reports True (#2427)."""
        from world.magic.factories import CharacterAuraFactory

        aura = CharacterAuraFactory(character=self.character.sheet_data)
        self.cd_a.from_glimpse = aura
        self.cd_a.save()

        distinctions = self._get_distinctions()
        by_name = {d["name"]: d for d in distinctions}
        assert by_name["Misbegotten"]["is_from_glimpse"] is True
        assert by_name["Strong Arm"]["is_from_glimpse"] is False


class TestDistinctionsEmpty(TestCase):
    """Tests for the distinctions section when no distinctions exist."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character with no distinctions."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="NoDist")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def test_distinctions_empty_list_when_none(self) -> None:
        """Distinctions section is an empty list when character has none."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        assert response.data["distinctions"] == []


class TestDistinctionsPrivacy(TestCase):
    """Server-side privacy for secret distinctions (final review, #1446).

    A foreign (non-owner, non-staff) viewer's GET must not surface a secret distinction —
    the public one is visible, the secret one is dropped entirely. The owner's own GET sees
    both, with ``is_secret`` flagging the gated row.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character with one public and one secret distinction."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="SecretDistChar")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        cls.public_distinction = DistinctionFactory(name="PublicHonor")
        cls.secret_distinction = DistinctionFactory(name="HiddenShame")

        cls.public_cd = CharacterDistinctionFactory(
            character=cls.character.sheet_data,
            distinction=cls.public_distinction,
            rank=1,
        )
        cls.secret_cd = CharacterDistinctionFactory(
            character=cls.character.sheet_data,
            distinction=cls.secret_distinction,
            rank=1,
            secret=SecretFactory(subject_sheet=cls.roster_entry.character_sheet),
        )

        # Foreign viewer: authenticated account with no tenure on this character.
        cls.foreign_player = PlayerDataFactory()

    def _get_distinctions(self, account) -> list:
        """Fetch the distinctions section from the API as the given account."""
        client = APIClient()
        client.force_authenticate(user=account)
        url = f"/api/character-sheets/{self.character.pk}/"
        response = client.get(url)
        assert response.status_code == 200
        return response.data["distinctions"]

    def test_foreign_viewer_does_not_see_secret_distinction(self) -> None:
        """A foreign account's GET must contain the public name but never the secret one."""
        distinctions = self._get_distinctions(self.foreign_player.account)
        names = {d["name"] for d in distinctions}

        assert "PublicHonor" in names
        assert "HiddenShame" not in names

    def test_owner_sees_both_distinctions_with_is_secret_flag(self) -> None:
        """The owner's own GET contains both, with is_secret true on the gated row."""
        distinctions = self._get_distinctions(self.player.account)
        by_name = {d["name"]: d for d in distinctions}

        assert set(by_name) == {"PublicHonor", "HiddenShame"}
        assert by_name["PublicHonor"]["is_secret"] is False
        assert by_name["HiddenShame"]["is_secret"] is True


class TestMagicSectionFull(TestCase):
    """Tests for the magic section with all sub-sections populated."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character with full magic data."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="MageChar")
        cls.sheet = CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        # --- Gift with resonances and techniques ---
        cls.resonance_resolve = ResonanceFactory(
            name="Resolve", affinity=ensure_canonical_affinities()[1]
        )
        cls.resonance_metal = ResonanceFactory(name="Metal")

        cls.gift = GiftFactory(name="Iron Will", description="Unyielding magical will.")
        cls.gift.resonances.add(cls.resonance_resolve, cls.resonance_metal)

        # Style is caster-derived (#2700): it comes from the sheet's Path, not the
        # technique, so the sheet gets a Path of Steel whose style is Manifestation.
        # The Path's stat and its style's skill are what her magic check rolls (#5394).
        cls.stat_stamina = StatTraitFactory(name="Stamina")
        cls.manifestation_skill = SkillFactory(name="Manifestation", category=TraitCategory.MAGIC)
        cls.style = TechniqueStyleFactory(name="Manifestation", skill=cls.manifestation_skill)
        cls.path = PathFactory(name="Path of Steel", style=cls.style, stats=[cls.stat_stamina])
        CharacterPathHistoryFactory(character=cls.sheet, path=cls.path)
        cls.technique = TechniqueFactory(
            name="Steel Skin",
            gift=cls.gift,
            level=3,
            description="Hardens skin to steel.",
        )

        cls.char_gift = CharacterGiftFactory(character=cls.sheet, gift=cls.gift)
        cls.char_technique = CharacterTechniqueFactory(character=cls.sheet, technique=cls.technique)

        # --- Motif with resonances and facets ---
        cls.motif = MotifFactory(
            character=cls.sheet,
            description="An aesthetic of enduring iron.",
        )
        cls.motif_resonance = MotifResonanceFactory(
            motif=cls.motif,
            resonance=cls.resonance_resolve,
        )
        cls.facet_spider = FacetFactory(name="Spider")
        cls.facet_silk = FacetFactory(name="Silk")
        MotifResonanceAssociationFactory(
            motif_resonance=cls.motif_resonance,
            facet=cls.facet_spider,
        )
        MotifResonanceAssociationFactory(
            motif_resonance=cls.motif_resonance,
            facet=cls.facet_silk,
        )
        cls.motif_style = MotifResonanceStyleFactory(
            motif_resonance=cls.motif_resonance,
            style__name="Enduring",
        )

        # --- Anima Ritual ---
        # Link character to its player account (the account a logged-in puppet has).
        cls.character.db_account = cls.player.account
        cls.character.save(update_fields=["db_account"])

        cls.stat_willpower = StatTraitFactory(name="Willpower")
        cls.melee_skill = SkillFactory(name="Melee", category=TraitCategory.COMBAT)
        cls.ritual = RitualFactory(
            execution_kind=RitualExecutionKind.SCENE_ACTION,
            service_function_path="",
            flow=None,
            author_account=cls.player.account,
            known_by=cls.sheet,
            description="Meditate with a blade in hand.",
        )
        RitualCheckConfigFactory(
            ritual=cls.ritual,
            stat=cls.stat_willpower,
            skill=cls.melee_skill,
            primal_resonance=cls.resonance_resolve,
        )

        # --- Aura (FK to ObjectDB) ---

        cls.aura = CharacterAuraFactory(
            character=cls.character.sheet_data,
            celestial=Decimal("20.00"),
            primal=Decimal("50.00"),
            abyssal=Decimal("30.00"),
            glimpse_story="A vision of iron chains.",
        )

        # --- Claimed resonance balance (#2032) ---
        cls.character_resonance = CharacterResonanceFactory(
            character_sheet=cls.sheet,
            resonance=cls.resonance_resolve,
            balance=15,
            lifetime_earned=40,
        )

        # --- Known ultimate (#4098) ---
        cls.audere_threshold = AudereThresholdFactory()
        cls.secret_technique = UltimateTechniqueFactory(
            gift=cls.gift, name="Secretname", description="Secret effect"
        )
        cls.known_ultimate = KnownUltimateFactory(
            character=cls.sheet, technique=cls.secret_technique
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def _get_magic(self) -> dict:
        """Fetch the magic section from the API."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        return response.data["magic"]

    def test_magic_is_not_null(self) -> None:
        """Magic section is returned when magic data exists."""
        magic = self._get_magic()
        assert magic is not None

    def test_magic_has_all_expected_keys(self) -> None:
        """Magic section contains gifts, motif, magic_check, anima_ritual, aura, resonances
        and ultimates. The magic check names the Path's stat and its style's skill (#5394)."""
        magic = self._get_magic()
        expected_keys = {
            "gifts",
            "motif",
            "magic_check",
            "anima_ritual",
            "aura",
            "resonances",
            "ultimates",
        }
        assert set(magic.keys()) == expected_keys
        assert magic["magic_check"] == {
            "stats": [{"id": self.stat_stamina.pk, "name": "Stamina"}],
            "skill": {"id": self.manifestation_skill.pk, "name": "Manifestation"},
        }

    def test_ultimates_known(self) -> None:
        """Known ultimates carry the technique's name/description and the authored label.

        Same visibility as the spellbook (#4098 leak table): the owner reads the
        discovered technique's real name/description, never the raw category word.
        """
        magic = self._get_magic()
        assert magic["ultimates"] == [
            {
                "name": "Secretname",
                "description": "Secret effect",
                "label": self.audere_threshold.label_for_category(
                    self.secret_technique.archetype_alignment
                ),
            }
        ]

    # --- Gift tests ---

    def test_gifts_list_length(self) -> None:
        """Gifts list contains the correct number of gifts."""
        magic = self._get_magic()
        assert len(magic["gifts"]) == 1

    def test_gift_name_and_description(self) -> None:
        """Gift entry contains correct name and description."""
        magic = self._get_magic()
        gift = magic["gifts"][0]
        assert gift["name"] == "Iron Will"
        assert gift["description"] == "Unyielding magical will."

    def test_gift_resonances(self) -> None:
        """Gift entry contains resonance names from the gift's M2M."""
        magic = self._get_magic()
        gift = magic["gifts"][0]
        assert set(gift["resonances"]) == {"Resolve", "Metal"}

    def test_gift_techniques(self) -> None:
        """Gift entry techniques carry name, level, the CASTER's style, description."""
        magic = self._get_magic()
        gift = magic["gifts"][0]
        assert len(gift["techniques"]) == 1
        tech = gift["techniques"][0]
        assert tech["name"] == "Steel Skin"
        assert tech["level"] == 3
        assert tech["style"] == "Manifestation"
        assert tech["description"] == "Hardens skin to steel."

    # --- Motif tests ---

    def test_motif_description(self) -> None:
        """Motif entry contains correct description."""
        magic = self._get_magic()
        assert magic["motif"]["description"] == "An aesthetic of enduring iron."

    def test_motif_resonances(self) -> None:
        """Motif entry contains resonances with names and facets."""
        magic = self._get_magic()
        resonances = magic["motif"]["resonances"]
        assert len(resonances) == 1
        assert resonances[0]["name"] == "Resolve"

    def test_motif_resonance_facets(self) -> None:
        """Motif resonance entry contains facet names."""
        magic = self._get_magic()
        facets = magic["motif"]["resonances"][0]["facets"]
        assert set(facets) == {"Spider", "Silk"}

    def test_motif_resonance_styles(self) -> None:
        """Motif resonance entry contains bound style names (#2030)."""
        magic = self._get_magic()
        styles = magic["motif"]["resonances"][0]["styles"]
        assert styles == ["Enduring"]

    # --- Anima Ritual tests ---

    def test_anima_ritual_stat(self) -> None:
        """Anima ritual entry contains the stat name."""
        magic = self._get_magic()
        assert magic["anima_ritual"]["stat"] == "Willpower"

    def test_anima_ritual_skill(self) -> None:
        """Anima ritual entry contains the skill name."""
        magic = self._get_magic()
        assert magic["anima_ritual"]["skill"] == "Melee"

    def test_anima_ritual_resonance(self) -> None:
        """Anima ritual entry names the Primal pick and leaves the outward pick blank."""
        magic = self._get_magic()
        assert magic["anima_ritual"]["primal_resonance"] == "Resolve"
        assert magic["anima_ritual"]["outward_resonance"] == ""

    def test_anima_ritual_description(self) -> None:
        """Anima ritual entry contains the description."""
        magic = self._get_magic()
        assert magic["anima_ritual"]["description"] == "Meditate with a blade in hand."

    # --- Aura tests ---

    def test_aura_celestial(self) -> None:
        """Aura entry contains the correct celestial percentage."""

        magic = self._get_magic()
        assert _aura_percents(magic["aura"])["celestial"] == Decimal("20.00")

    def test_aura_primal(self) -> None:
        """Aura entry contains the correct primal percentage."""

        magic = self._get_magic()
        assert _aura_percents(magic["aura"])["primal"] == Decimal("50.00")

    def test_aura_abyssal(self) -> None:
        """Aura entry contains the correct abyssal percentage."""

        magic = self._get_magic()
        assert _aura_percents(magic["aura"])["abyssal"] == Decimal("30.00")

    def test_aura_glimpse_story(self) -> None:
        """Aura entry contains the glimpse story."""
        magic = self._get_magic()
        assert magic["aura"]["glimpse_story"] == "A vision of iron chains."

    def test_aura_id(self) -> None:
        """Aura entry contains its own id, so the frontend can address aura actions (#2427)."""
        magic = self._get_magic()
        assert magic["aura"]["id"] == self.aura.pk

    def test_aura_glimpse_state_and_tags(self) -> None:
        """Aura entry contains glimpse_state and chosen glimpse_tags (#2427)."""
        tag = GlimpseTagFactory(axis=GlimpseTagAxis.TONE, slug="ms-tone")
        CharacterGlimpseTagFactory(aura=self.aura, tag=tag)
        self.aura.glimpse_state = GlimpseState.TAGS_ONLY
        self.aura.save()

        magic = self._get_magic()
        assert magic["aura"]["glimpse_state"] == GlimpseState.TAGS_ONLY
        tags = magic["aura"]["glimpse_tags"]
        assert len(tags) == 1
        assert tags[0]["id"] == tag.pk
        assert tags[0]["axis"] == GlimpseTagAxis.TONE
        assert tags[0]["name"] == tag.name
        assert tags[0]["description"] == tag.description

    def test_aura_glimpse_tags_follow_a_save(self) -> None:
        """The sheet shows the tags a save just wrote, not the ones it first loaded (#5193).

        The aura is identity-mapped, so the list the sheet reads lives on one shared
        object. Before #5193 nothing cleared it: the Glimpse editor saved a pick and the
        sheet went on answering with the old one.
        """
        from world.magic.services.glimpse import set_glimpse_tags

        first = GlimpseTagFactory(axis=GlimpseTagAxis.REFLECTION, slug="ms-first", name="First")
        second = GlimpseTagFactory(axis=GlimpseTagAxis.REFLECTION, slug="ms-second", name="Second")

        set_glimpse_tags(self.aura, [first], axis=GlimpseTagAxis.REFLECTION)
        before = [tag["name"] for tag in self._get_magic()["aura"]["glimpse_tags"]]
        set_glimpse_tags(self.aura, [second], axis=GlimpseTagAxis.REFLECTION)
        after = [tag["name"] for tag in self._get_magic()["aura"]["glimpse_tags"]]
        set_glimpse_tags(self.aura, [], axis=GlimpseTagAxis.REFLECTION)
        cleared = [tag["name"] for tag in self._get_magic()["aura"]["glimpse_tags"]]

        assert before == ["First"]
        assert after == ["Second"]
        assert cleared == []

    def test_aura_can_finish_glimpse_true_for_owner_when_unfinished(self) -> None:
        """Owner sees can_finish_glimpse=True while a part has no answer (#2427, #5292).

        The fixture's story is written. Before #5292 that closed the door for good,
        which shut a part left unanswered away with the card it gives.
        """
        GlimpseTagFactory(axis=GlimpseTagAxis.TONE, slug="ms-open-tone")

        magic = self._get_magic()
        assert magic["aura"]["can_finish_glimpse"] is True

    def test_aura_can_finish_glimpse_false_when_complete(self) -> None:
        """The owner sees can_finish_glimpse=False once the story is written and every
        part that has answers is answered (#2427, #5292)."""
        from world.magic.services.glimpse import set_glimpse_tags

        tone = GlimpseTagFactory(axis=GlimpseTagAxis.TONE, slug="ms-done-tone")
        set_glimpse_tags(self.aura, [tone], axis=GlimpseTagAxis.TONE)

        magic = self._get_magic()
        set_glimpse_tags(self.aura, [], axis=GlimpseTagAxis.TONE)
        assert magic["aura"]["can_finish_glimpse"] is False

    def test_aura_shows_the_memory_state_and_no_memory_closes_the_door(self) -> None:
        """#5292: the sheet says how much of the Glimpse is remembered; with no memory
        the player has nothing to finish, whatever is unanswered."""
        from world.magic.constants import GlimpseMemory
        from world.magic.services.glimpse import set_glimpse_memory

        GlimpseTagFactory(axis=GlimpseTagAxis.TONE, slug="ms-lost-tone")
        assert self._get_magic()["aura"]["glimpse_memory"] == GlimpseMemory.REMEMBERED

        set_glimpse_memory(self.aura, GlimpseMemory.NO_MEMORY)
        magic = self._get_magic()
        set_glimpse_memory(self.aura, GlimpseMemory.REMEMBERED)
        assert magic["aura"]["glimpse_memory"] == GlimpseMemory.NO_MEMORY
        assert magic["aura"]["can_finish_glimpse"] is False

    def test_aura_can_finish_glimpse_false_for_non_privileged_viewer(self) -> None:
        """A non-owner viewer who can see the section never sees can_finish_glimpse=True (#2427)."""
        GlimpseTagFactory(axis=GlimpseTagAxis.TONE, slug="ms-viewer-tone")
        self.sheet.magic_visibility = SheetVisibility.PUBLIC
        self.sheet.save(update_fields=["magic_visibility"])

        viewer = AccountFactory()
        client = APIClient()
        client.force_authenticate(user=viewer)
        response = client.get(f"/api/character-sheets/{self.character.pk}/")

        assert response.status_code == 200
        assert response.data["magic"]["aura"]["can_finish_glimpse"] is False

    # --- Resonance balance tests (#2032) ---

    def test_resonances_list_length(self) -> None:
        """Resonances list contains one entry per claimed CharacterResonance row."""
        magic = self._get_magic()
        assert len(magic["resonances"]) == 1

    def test_resonance_balance_and_lifetime_earned(self) -> None:
        """Resonance entry contains name, balance, and lifetime earned."""
        magic = self._get_magic()
        entry = magic["resonances"][0]
        assert entry["name"] == "Resolve"
        assert entry["balance"] == 15
        assert entry["lifetime_earned"] == 40


class TestMagicNull(TestCase):
    """Tests for the magic section when no magic data exists."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character with no magic data at all."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="NoMagic")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def test_magic_null_when_no_data(self) -> None:
        """Magic section is null when character has no magic data."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        assert response.data["magic"] is None


class TestMagicPartialData(TestCase):
    """Tests for the magic section with only some sub-sections populated."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character with only an aura (no gifts, motif, or ritual)."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="PartialMage")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        CharacterAuraFactory(
            character=cls.character.sheet_data,
            celestial=Decimal("33.33"),
            primal=Decimal("33.34"),
            abyssal=Decimal("33.33"),
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def test_magic_not_null_with_only_aura(self) -> None:
        """Magic section is not null when only aura exists."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        magic = response.data["magic"]
        assert magic is not None

    def test_gifts_empty_when_none_exist(self) -> None:
        """Gifts list is empty when character has no gifts."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        magic = response.data["magic"]
        assert magic["gifts"] == []

    def test_motif_null_when_not_set(self) -> None:
        """Motif is null when character has no motif."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        magic = response.data["magic"]
        assert magic["motif"] is None

    def test_anima_ritual_null_when_not_set(self) -> None:
        """Anima ritual is null when character has no ritual."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        magic = response.data["magic"]
        assert magic["anima_ritual"] is None

    def test_aura_present(self) -> None:
        """Aura data is present when aura exists."""

        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        magic = response.data["magic"]
        assert _aura_percents(magic["aura"])["celestial"] == Decimal("33.33")


class TestAuraShareTieOrder(TestCase):
    """The sheet lists tied aura shares in the same order the main affinity names."""

    def test_a_tie_lists_primal_first(self) -> None:
        # Celestial is created first, so its affinity id is the lower one; the tie
        # order still puts Primal ahead of it.
        aura = CharacterAuraFactory(
            celestial=Decimal("50.00"), primal=Decimal("50.00"), abyssal=Decimal("0.00")
        )
        names = [entry["affinity_name"] for entry in _aura_share_entries(aura)]
        assert names == ["Primal", "Celestial"]


class TestMagicGiftWithoutTechniques(TestCase):
    """Tests for a gift that has no techniques yet."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character with a gift but no techniques."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="NewMage")
        cls.sheet = CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        cls.gift = GiftFactory(name="Shadow Walk", description="Move through shadows.")
        CharacterGiftFactory(character=cls.sheet, gift=cls.gift)

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def test_gift_techniques_empty(self) -> None:
        """Gift entry has empty techniques list when character has none."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        magic = response.data["magic"]
        gift = magic["gifts"][0]
        assert gift["techniques"] == []
        assert gift["name"] == "Shadow Walk"


class TestStorySection(TestCase):
    """Tests for the story section of the character sheet API response."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character with story text."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="Storyteller")
        cls.sheet = CharacterSheetFactory(
            character=cls.character,
            background="Born under a blood moon.",
        )
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def _get_story(self) -> dict:
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        return response.data["story"]

    def test_story_has_expected_keys(self) -> None:
        """Story section contains background and origin-story fields."""
        story = self._get_story()
        assert set(story.keys()) == {
            "background",
            "origin_story_state",
            "origin_slots",
        }

    def test_story_background(self) -> None:
        """background comes from CharacterSheet.background."""
        story = self._get_story()
        assert story["background"] == "Born under a blood moon."

    def test_actor_sheet_block(self) -> None:
        """The block carries the enemy and the Introductions, and no longer the three
        answers (#3621, #5381)."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        block = response.data["actor_sheet"]
        assert set(block) == {"enemy_public_line", "enemy", "introductions"}
        assert block["enemy_public_line"] == ""
        assert block["enemy"] is None
        assert block["introductions"] == []


class TestStoryEmpty(TestCase):
    """Tests for the story section when fields are blank."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="EmptyStory")
        CharacterSheetFactory(
            character=cls.character,
            background="",
        )
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def test_story_fields_empty_strings(self) -> None:
        """Story fields are empty strings when not set."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        story = response.data["story"]
        assert story["background"] == ""


class TestGoalsSection(TestCase):
    """Tests for the goals section of the character sheet API response."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="GoalChar")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        cls.goal_mastery = CharacterGoalFactory(
            character=cls.character.sheet_data,
            title="Mastery",
            points=10,
            description="Become the best swordsman.",
        )
        cls.goal_standing = CharacterGoalFactory(
            character=cls.character.sheet_data,
            title="Standing",
            points=20,
            description="",
            status=GoalStatus.COMPLETED,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def _get_goals(self) -> list:
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        return response.data["goals"]

    def test_goals_returns_correct_count(self) -> None:
        """Goals section returns all character goals."""
        goals = self._get_goals()
        assert len(goals) == 2

    def test_goal_entry_keys(self) -> None:
        """Each goal entry has id, title, description, ordinal, points, status, and who
        can see it (#5381)."""
        goals = self._get_goals()
        for entry in goals:
            assert set(entry.keys()) == {
                "id",
                "title",
                "description",
                "ordinal",
                "points",
                "status",
                "visibility",
                "is_shareable",
                "public_reach",
                "secret_level",
            }

    def test_goal_entry_values(self) -> None:
        """Goal entries contain correct values."""
        goals = self._get_goals()
        by_title = {g["title"]: g for g in goals}

        mastery = by_title["Mastery"]
        assert mastery["id"] == self.goal_mastery.pk
        assert mastery["points"] == 10
        assert mastery["description"] == "Become the best swordsman."
        assert mastery["status"] == GoalStatus.ACTIVE

        # A completed goal is listed as the record it is, with its status.
        standing = by_title["Standing"]
        assert standing["points"] == 20
        assert standing["description"] == ""
        assert standing["status"] == GoalStatus.COMPLETED


class TestGoalsEmpty(TestCase):
    """Tests for the goals section when no goals exist."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="NoGoals")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def test_goals_empty_list_when_none(self) -> None:
        """Goals section is an empty list when character has no goals."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        assert response.data["goals"] == []


class TestPersonasSection(TestCase):
    """Tests for the personas section of the character sheet API response."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="PersonaChar")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        # Persona with thumbnail
        cls.char_identity = CharacterSheetFactory(character=cls.character)
        cls.media = MediaFactory(
            player_data=cls.player,
            cloudinary_url="https://res.cloudinary.com/test/image/upload/iron_voice.jpg",
        )
        cls.persona_with_thumb = PersonaFactory(
            character_sheet=cls.char_identity.character.sheet_data,
            name="The Iron Voice",
            thumbnail=cls.media,
        )

        # Persona without thumbnail
        cls.persona_no_thumb = PersonaFactory(
            character_sheet=cls.char_identity.character.sheet_data,
            name="Shadow",
            thumbnail=None,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def _get_personas(self) -> list:
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        return response.data["personas"]

    def test_personas_returns_correct_count(self) -> None:
        """Personas section returns all character personas."""
        personas = self._get_personas()
        # 2 explicit personas + 1 primary persona auto-created by CharacterSheetFactory
        assert len(personas) == 3

    def test_persona_entry_keys(self) -> None:
        """Each persona entry has id, name, thumbnail (#2632 dropped description)."""
        personas = self._get_personas()
        for entry in personas:
            assert set(entry.keys()) == {"id", "name", "thumbnail"}

    def test_persona_with_thumbnail(self) -> None:
        """Persona with thumbnail returns cloudinary URL."""
        personas = self._get_personas()
        by_name = {g["name"]: g for g in personas}
        iron = by_name["The Iron Voice"]
        assert iron["id"] == self.persona_with_thumb.pk
        assert iron["thumbnail"] == ("https://res.cloudinary.com/test/image/upload/iron_voice.jpg")

    def test_persona_without_thumbnail(self) -> None:
        """A mask with no thumbnail shows the placeholder, never nothing (#4889)."""
        personas = self._get_personas()
        by_name = {g["name"]: g for g in personas}
        shadow = by_name["Shadow"]
        assert shadow["id"] == self.persona_no_thumb.pk
        assert shadow["thumbnail"] == BUILTIN_FACE_PLACEHOLDER_URL


class TestPersonasEmpty(TestCase):
    """Tests for the personas section when no personas exist."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="NoPersonas")
        # Opt out of factory PRIMARY persona creation so the response has
        # an empty personas list.
        CharacterSheetFactory(character=cls.character, primary_persona=False)
        cls.roster_entry = RosterEntryFactory(
            character_sheet__character=cls.character,
            character_sheet__primary_persona=False,
        )
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def test_personas_empty_list_when_none(self) -> None:
        """Personas section is an empty list when character has none."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        assert response.data["personas"] == []


class TestThemingSection(TestCase):
    """Tests for the theming section of the character sheet API response."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="ThemeChar")
        cls.realm = RealmFactory(name="The Compact")
        cls.species = SpeciesFactory(name="Daeva")
        cls.sheet = CharacterSheetFactory(
            character=cls.character,
            origin_realm=cls.realm,
            species=cls.species,
        )
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        cls.aura = CharacterAuraFactory(
            character=cls.character.sheet_data,
            celestial=Decimal("20.00"),
            primal=Decimal("50.00"),
            abyssal=Decimal("30.00"),
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def _get_theming(self) -> dict:
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        return response.data["theming"]

    def test_theming_has_expected_keys(self) -> None:
        """Theming section contains only aura."""
        theming = self._get_theming()
        assert set(theming.keys()) == {"aura"}

    def test_theming_aura_values(self) -> None:
        """Theming aura contains celestial, primal, abyssal percentages."""

        theming = self._get_theming()
        aura = theming["aura"]
        assert _aura_percents(aura)["celestial"] == Decimal("20.00")
        assert _aura_percents(aura)["primal"] == Decimal("50.00")
        assert _aura_percents(aura)["abyssal"] == Decimal("30.00")


@tag("regression")
class TestThemingForAnotherViewer(TestCase):
    """Regression for #5403.

    The sheet sent the character's real aura shares to every viewer, through a mask too.
    Another character's aura is read only with a sight.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        RosterTenureFactory(
            player_data=PlayerDataFactory(),
            roster_entry=RosterEntryFactory(character_sheet=cls.sheet),
            player_number=1,
        )
        CharacterAuraFactory(
            character=cls.sheet,
            celestial=Decimal("20.00"),
            primal=Decimal("50.00"),
            abyssal=Decimal("30.00"),
        )

    def _theming_for(self, account) -> dict:
        client = APIClient()
        client.force_authenticate(user=account)
        response = client.get(f"/api/character-sheets/{self.sheet.pk}/")
        assert response.status_code == 200
        return response.data["theming"]

    def test_another_player_is_sent_no_aura(self) -> None:
        assert self._theming_for(PlayerDataFactory().account)["aura"] is None

    def test_staff_are_sent_the_aura(self) -> None:
        assert self._theming_for(AccountFactory(is_staff=True))["aura"] is not None


class TestThemingNulls(TestCase):
    """Tests for the theming section when optional data is missing."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="NoTheme")
        CharacterSheetFactory(
            character=cls.character,
            origin_realm=None,
            species=None,
        )
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def test_aura_null_when_no_aura(self) -> None:
        """aura is null when character has no aura."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        assert response.data["theming"]["aura"] is None


class TestProfilePictureSection(TestCase):
    """Tests for the profile_picture field of the character sheet."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="PicChar")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        # The worn look (#4151): a picture with its 4:5 crop.
        cls.tenure_media = TenureMediaFactory(
            tenure=cls.tenure,
            media__cloudinary_url="https://res.cloudinary.com/test/image/upload/profile.jpg",
            crop_x=40,
            crop_y=0,
            crop_width=320,
        )
        cls.roster_entry.profile_picture = cls.tenure_media
        cls.roster_entry.save(update_fields=["profile_picture"])

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def test_profile_picture_url(self) -> None:
        """profile_picture is the worn look's cropped URL."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        assert response.data["profile_picture"] == (
            "https://res.cloudinary.com/test/image/upload/c_crop,x_40,y_0,w_320,h_400/profile.jpg"
        )


class TestLooksSection(TestCase):
    """The plate's looks strip (#3898, #4151): every look the character may show.

    A look is a picture with a saved 4:5 crop. The strip is the same for every viewer
    with an account: the current player's looks and the character's art, worn first,
    each at its cropped URL. A plain picture is not a look, an NSFW picture never is,
    and character art the player hid is gone from it.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.stranger = PlayerDataFactory()
        cls.friend = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="LooksChar")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )
        befriend(cls.player, cls.friend)
        cls.guarded_mood = MoodOptionFactory(name="Guarded")
        upload = "https://res.cloudinary.com/test/image/upload/"

        cls.worn = TenureMediaFactory(
            tenure=cls.tenure,
            look=cls.guarded_mood,
            media__cloudinary_url=f"{upload}worn.jpg",
            crop_x=0,
            crop_y=0,
            crop_width=200,
            sort_order=1,
        )
        # A second look, untagged: worth having before anyone names a mood.
        cls.untagged = TenureMediaFactory(
            tenure=cls.tenure,
            media__cloudinary_url=f"{upload}untagged.jpg",
            crop_x=0,
            crop_y=0,
            crop_width=200,
            sort_order=0,
        )
        # A plain picture: in the gallery, not on the strip.
        TenureMediaFactory(tenure=cls.tenure, media__cloudinary_url=f"{upload}plain.jpg")
        # Character art the player hid.
        cls.hidden_art = TenureMediaFactory(
            tenure=None,
            roster_entry=cls.roster_entry,
            media__cloudinary_url=f"{upload}hidden.jpg",
            crop_x=0,
            crop_y=0,
            crop_width=200,
        )
        HiddenCharacterArt.objects.create(tenure=cls.tenure, picture=cls.hidden_art)
        cls.roster_entry.profile_picture = cls.worn
        cls.roster_entry.save(update_fields=["profile_picture"])

    def setUp(self) -> None:
        self.client = APIClient()

    def _sheet(self, player) -> dict:
        self.client.force_authenticate(user=player.account)
        response = self.client.get(f"/api/character-sheets/{self.character.pk}/")
        assert response.status_code == 200
        return response.data

    def test_the_worn_look_leads_at_its_crop(self) -> None:
        looks = self._sheet(self.player)["looks"]
        assert looks[0]["tenure_media_id"] == self.worn.pk
        assert looks[0]["is_current"] is True
        assert looks[0]["look"] == "Guarded"
        assert looks[0]["url"].endswith("/upload/c_crop,x_0,y_0,w_200,h_250/worn.jpg")
        assert [row["is_current"] for row in looks].count(True) == 1

    def test_only_looks_reach_the_strip(self) -> None:
        for viewer in (self.player, self.stranger):
            ids = {row["tenure_media_id"] for row in self._sheet(viewer)["looks"]}
            assert ids == {self.worn.pk, self.untagged.pk}

    def test_untagged_look_carries_a_blank_mood(self) -> None:
        looks = self._sheet(self.player)["looks"]
        untagged = next(row for row in looks if row["tenure_media_id"] == self.untagged.pk)
        assert untagged["look"] == ""

    def test_who_counts_as_a_friend_for_the_nsfw_veil(self) -> None:
        assert self._sheet(self.player)["viewer_is_friend"] is True
        assert self._sheet(self.friend)["viewer_is_friend"] is True
        assert self._sheet(self.stranger)["viewer_is_friend"] is False

    def test_plate_ink_defaults_to_ember_and_is_ungated(self) -> None:
        """The ink is OOC chrome — it says nothing about the character, so nobody is gated."""
        self.client.force_authenticate(user=self.stranger.account)
        response = self.client.get(f"/api/character-sheets/{self.character.pk}/")
        assert response.data["plate_ink"] == "ember"


class TestWornSection(TestCase):
    """The Physical section's Wearing block (#3898): what the character has on.

    Only the owner and staff are sent it (#5403, ADR-5403-F): others see clothing by looking
    in the room. The #2985 layer walk flags a piece covered by something opaque above it.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.stranger = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="WornChar")
        cls.sheet = CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet=cls.sheet)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        # A plain coat over a shift at the same region: the coat shows, the shift does
        # not. A plain cut conceals what is beneath it by default.
        cls.coat = ItemInstanceFactory(
            custom_name="Ash-Grey Coat",
            custom_description="Cut long, and mended at one cuff.",
        )
        cls.shift = ItemInstanceFactory(custom_name="Linen Shift", custom_description="Plain.")
        EquippedItemFactory(
            character=cls.sheet,
            item_instance=cls.coat,
            body_region=BodyRegion.TORSO,
            equipment_layer=EquipmentLayer.OUTER,
        )
        EquippedItemFactory(
            character=cls.sheet,
            item_instance=cls.shift,
            body_region=BodyRegion.TORSO,
            equipment_layer=EquipmentLayer.BASE,
        )

    def setUp(self) -> None:
        self.client = APIClient()

    def _worn(self, player) -> list[dict]:
        self.client.force_authenticate(user=player.account)
        response = self.client.get(f"/api/character-sheets/{self.character.pk}/")
        assert response.status_code == 200
        return response.data["worn"]

    def test_a_stranger_is_sent_nothing_worn(self) -> None:
        """What is worn is seen in the room, never on the roster page (#5403)."""
        assert self._worn(self.stranger) == []

    def test_the_owner_sees_the_covered_piece_flagged(self) -> None:
        worn = {row["name"]: row for row in self._worn(self.player)}
        assert set(worn) == {"Ash-Grey Coat", "Linen Shift"}
        assert worn["Linen Shift"]["is_hidden"] is True
        assert worn["Ash-Grey Coat"]["is_hidden"] is False

    def test_wearing_nothing_renders_no_block(self) -> None:
        """Render-or-vanish: an empty list, not a row saying the character is bare."""
        bare = CharacterFactory(db_key="BareChar")
        bare_sheet = CharacterSheetFactory(character=bare)
        RosterEntryFactory(character_sheet=bare_sheet)
        self.client.force_authenticate(user=AccountFactory(is_staff=True))
        response = self.client.get(f"/api/character-sheets/{bare.pk}/")
        assert response.data["worn"] == []


class TestMentorsSection(TestCase):
    """Ties' Mentors block (#3898): the Mentor's Vow bonds a character holds (#1165).

    Both directions ride one list, each row saying what the OTHER party is. Owner and
    staff only, matching the covenant roles it sits beside on the same page — a vow is
    sworn inside a covenant, and publishing it would say more about the covenant than
    about the character.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.stranger = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="MentorChar")
        cls.sheet = CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet=cls.sheet)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        cls.covenant = CovenantFactory(name="The Lantern Vigil")
        cls.teacher = CharacterSheetFactory(character=CharacterFactory(db_key="Maelis"))
        cls.student = CharacterSheetFactory(character=CharacterFactory(db_key="Corwin"))
        MentorBondFactory(
            covenant=cls.covenant,
            mentor_sheet=cls.teacher,
            sidekick_sheet=cls.sheet,
        )
        MentorBondFactory(
            covenant=cls.covenant,
            mentor_sheet=cls.sheet,
            sidekick_sheet=cls.student,
        )

    def setUp(self) -> None:
        self.client = APIClient()

    def _mentors(self, player) -> list[dict]:
        self.client.force_authenticate(user=player.account)
        response = self.client.get(f"/api/character-sheets/{self.character.pk}/")
        assert response.status_code == 200
        return response.data["mentors"]

    def test_both_directions_ride_one_list_named_by_role(self) -> None:
        rows = {row["name"]: row for row in self._mentors(self.player)}
        assert set(rows) == {"Maelis", "Corwin"}
        assert rows["Maelis"]["role"] == "Mentor"
        assert rows["Corwin"]["role"] == "Student"
        assert rows["Maelis"]["covenant"] == "The Lantern Vigil"

    def test_a_dissolved_vow_is_not_a_bond(self) -> None:
        MentorBond.objects.filter(sidekick_sheet=self.student).update_with_reason(
            reason="test fixture: simulate stale row",
            dissolved_at=timezone.now(),
        )
        try:
            assert [row["name"] for row in self._mentors(self.player)] == ["Maelis"]
        finally:
            MentorBond.objects.filter(sidekick_sheet=self.student).update_with_reason(
                reason="test fixture: simulate stale row",
                dissolved_at=None,
            )

    def test_a_stranger_is_told_nothing_of_their_vows(self) -> None:
        assert self._mentors(self.stranger) == []


class TestDomainsSection(TestCase):
    """Estate's Domains block (#3901): the land this character's organizations hold.

    The point is discovery. A player coming onto a roster character may have no idea
    their house holds a keep, or where it is, and nothing else on the sheet could tell
    them. The gate is ACTIVE membership and nothing more: a domain is the organization's,
    and whether this character may walk into it is a tenancy question about the land.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.stranger = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="DomainChar")
        cls.sheet = CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet=cls.sheet)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )
        cls.persona = cls.sheet.primary_persona

        cls.house = OrganizationFactory(name="House du Verane")
        cls.keep = create_domain(
            area=AreaFactory(level=AreaLevel.COUNTY, name="The Lantern Ward"),
            name="Thornmere",
            owner_org=cls.house,
        )
        cls.membership = OrganizationMembershipFactory(persona=cls.persona, organization=cls.house)

        # A house the character does NOT belong to, holding land of its own.
        cls.other_house = OrganizationFactory(name="House Blackspire")
        create_domain(
            area=AreaFactory(level=AreaLevel.COUNTY, name="The Salt Coast"),
            name="Blackspire Hold",
            owner_org=cls.other_house,
        )

    def setUp(self) -> None:
        self.client = APIClient()

    def _domains(self, player) -> list[dict]:
        self.client.force_authenticate(user=player.account)
        response = self.client.get(f"/api/character-sheets/{self.character.pk}/")
        assert response.status_code == 200
        return response.data["domains"]

    def test_names_the_land_whose_it_is_and_where(self) -> None:
        rows = self._domains(self.player)
        assert len(rows) == 1
        assert rows[0]["name"] == "Thornmere"
        assert rows[0]["organization"] == "House du Verane"
        assert rows[0]["where"] == "The Lantern Ward"

    def test_land_of_a_house_they_do_not_belong_to_is_not_theirs_to_read(self) -> None:
        names = {row["name"] for row in self._domains(self.player)}
        assert "Blackspire Hold" not in names

    def test_leaving_the_house_gives_up_its_land(self) -> None:
        """Membership is CURRENT membership: left_at and exiled_at both null."""
        self.membership.left_at = timezone.now()
        self.membership.save(update_fields=["left_at"])
        try:
            assert self._domains(self.player) == []
        finally:
            self.membership.left_at = None
            self.membership.save(update_fields=["left_at"])

    def test_a_house_that_holds_nothing_contributes_nothing(self) -> None:
        """Render-or-vanish: most organizations hold no land at all."""
        landless = OrganizationFactory(name="The Tallow Row Pawn")
        OrganizationMembershipFactory(persona=self.persona, organization=landless)
        names = {row["organization"] for row in self._domains(self.player)}
        assert "The Tallow Row Pawn" not in names

    def test_a_stranger_is_told_nothing(self) -> None:
        """Estate is the owner's section entire — purse, law and land alike."""
        assert self._domains(self.stranger) == []


class TestStandingAndCovenantSections(TestCase):
    """Ties' rail (#3906): where a character stands, and the covenants they hold.

    Two rulings with two different gates. Covenant is PUBLIC — a covenant role is a
    thing a character IS in the world, the way a title is, and the Titles block beside
    it has always been public. Standing rides ``standing_visibility``, the only sheet
    tier defaulting to FRIENDS rather than SELF, because what a house thinks of you is
    something your friends would know.

    Both ride the payload rather than their own endpoints because every endpoint that
    serves this data is scoped to personas the REQUESTER plays.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.stranger = PlayerDataFactory()
        cls.friend = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="StandingChar")
        cls.sheet = CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet=cls.sheet)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )
        cls.persona = cls.sheet.primary_persona

        cls.house = OrganizationFactory(name="House du Verane")
        cls.membership = OrganizationMembershipFactory(persona=cls.persona, organization=cls.house)
        OrganizationReputationFactory(persona=cls.persona, organization=cls.house, value=0)
        cls.role = CharacterCovenantRoleFactory(character_sheet=cls.sheet)

    def setUp(self) -> None:
        self.client = APIClient()

    def _payload(self, player) -> dict:
        self.client.force_authenticate(user=player.account)
        response = self.client.get(f"/api/character-sheets/{self.character.pk}/")
        assert response.status_code == 200
        return response.data

    def test_a_stranger_sees_the_covenant_role(self) -> None:
        """Apostate's ruling: Covenant is public."""
        covenants = self._payload(self.stranger)["covenants"]
        assert len(covenants) == 1
        assert covenants[0]["covenant"] == self.role.covenant.name
        assert covenants[0]["role"] == self.role.covenant_role.name
        assert covenants[0]["rank"] == self.role.rank.name

    def test_a_stranger_does_not_see_standing(self) -> None:
        """FRIENDS is the default, and a stranger is not one."""
        standing = self._payload(self.stranger)["standing"]
        assert standing == {"memberships": [], "reputations": []}

    def test_a_friend_sees_standing_on_an_otherwise_default_sheet(self) -> None:
        """The middle tier, which is the whole point of the ruling (#3923).

        #3906 shipped without this test and the feature did not work: the resolver's
        short-circuit listed four visibility fields by hand and ``standing_visibility``
        was not among them, so on a sheet whose other four tiers are all SELF -- the
        default every character has -- it returned the PUBLIC rank without ever reading
        the allow list, and the friend was resolved as a stranger.
        """
        befriend(self.player, self.friend)
        standing = self._payload(self.friend)["standing"]
        assert [row["organization"] for row in standing["memberships"]] == ["House du Verane"]
        assert [row["organization"] for row in standing["reputations"]] == ["House du Verane"]

    def test_goals_are_the_owners_and_staffs_whoever_else_is_allowed(self) -> None:
        """#4106: goals carry no tier. The owner and staff read them; a friend on the
        allow list, who meets every FRIENDS tier the sheet has, gets none."""
        from world.goals.factories import CharacterGoalFactory

        CharacterGoalFactory(character=self.sheet, title="Prove worthy", points=5, ordinal=1)
        CharacterGoalFactory(character=self.sheet, title="Find out who did it", points=5, ordinal=2)
        befriend(self.player, self.friend)

        owner_goals = self._payload(self.player)["goals"]
        assert [g["title"] for g in owner_goals] == ["Prove worthy", "Find out who did it"], (
            owner_goals
        )
        for other in (self.friend, self.stranger):
            assert self._payload(other)["goals"] == []

    def test_the_beats_are_the_owners_and_staffs_and_a_beat_row_refreshes_the_sheet(self) -> None:
        """#4124: the private sheet's beats never reach a friend or a stranger, and a
        beat row saved after the first read shows on the next (ADR-0278)."""
        from world.character_creation.factories import LifeBeatFactory
        from world.character_creation.models import CharacterOriginSlot

        beat = LifeBeatFactory(name="The household")
        befriend(self.player, self.friend)
        assert self._payload(self.player)["beats"] == []
        # By pk, not ``self.sheet``: Django hands each test a deep copy of the class-level
        # row, and the clear has to land on the identity-mapped instance the view reads.
        CharacterOriginSlot.objects.create(sheet_id=self.sheet.pk, beat=beat, value="A line.")
        owner_beats = self._payload(self.player)["beats"]
        self.assertEqual(
            [(b["name"], b["line"], b["unknown"], list(b["answers"])) for b in owner_beats],
            [("The household", "A line.", False, [])],
        )
        for other in (self.friend, self.stranger):
            assert self._payload(other)["beats"] == []

    def test_a_houses_verdict_rides_the_standing_entry(self) -> None:
        """#4106: favor shows as its label beside the title, and the default shows nothing."""
        from world.societies.constants import MembershipFavor

        befriend(self.player, self.friend)
        row = self._payload(self.friend)["standing"]["memberships"][0]
        assert row["favor"] == ""
        assert row["favor_note"] == ""
        self.membership.favor = MembershipFavor.EXILED
        self.membership.favor_note = "for the attempt on the throne"
        self.membership.save(update_fields=["favor", "favor_note"])
        row = self._payload(self.friend)["standing"]["memberships"][0]
        assert row["favor"] == "Exiled"
        assert row["favor_note"] == "for the attempt on the throne"
        assert row["title"]  # still a member, still titled

    def test_every_visibility_tier_is_discoverable_from_the_model(self) -> None:
        """The guard on #3923's recurrence shape.

        ``_viewer_access_level`` asks the model which tiers exist. If a future tier is
        declared with anything but ``SheetVisibility.choices`` it drops out of that
        answer silently and the resolver grants MORE access than intended, so pin the
        naming convention to the derivation: the two must name the same set.
        """
        by_convention = {
            field.name
            for field in CharacterSheet._meta.get_fields()
            if field.name.endswith("_visibility")
        }
        assert set(CharacterSheet.visibility_field_names()) == by_convention
        assert "standing_visibility" in by_convention

    def test_the_owner_sees_which_houses_and_what_each_thinks(self) -> None:
        standing = self._payload(self.player)["standing"]
        assert [row["organization"] for row in standing["memberships"]] == ["House du Verane"]
        assert [row["organization"] for row in standing["reputations"]] == ["House du Verane"]

    def test_the_owner_reads_why_and_a_friend_does_not(self) -> None:
        """#4448: the reason lines beside a tier are the owner's and staff's; a friend allowed
        to see the tier is not told what the character did to earn it."""
        from world.societies.factories import OrganizationReputationEventFactory
        from world.societies.models import OrganizationReputation

        reputation = OrganizationReputation.objects.get(
            persona=self.persona, organization=self.house
        )
        OrganizationReputationEventFactory(reputation=reputation, tier_after="disliked")
        befriend(self.player, self.friend)

        owner_row = self._payload(self.player)["standing"]["reputations"][0]
        assert owner_row["reasons"] == ["Disliked"]
        friend_row = self._payload(self.friend)["standing"]["reputations"][0]
        assert friend_row["reasons"] == []

    def test_reputation_is_the_named_tier_never_the_raw_value(self) -> None:
        """The standing convention the org serializer sets, kept here."""
        row = self._payload(self.player)["standing"]["reputations"][0]
        assert isinstance(row["tier"], str)
        assert "value" not in row

    def test_opening_standing_to_everyone_shows_a_stranger(self) -> None:
        """The option the ruling asks for: friends by default, public on request."""
        self.sheet.standing_visibility = SheetVisibility.PUBLIC
        self.sheet.save(update_fields=["standing_visibility"])
        try:
            standing = self._payload(self.stranger)["standing"]
            assert [row["organization"] for row in standing["memberships"]] == ["House du Verane"]
        finally:
            self.sheet.standing_visibility = SheetVisibility.FRIENDS
            self.sheet.save(update_fields=["standing_visibility"])

    def test_leaving_the_house_drops_it_from_standing(self) -> None:
        self.membership.left_at = timezone.now()
        self.membership.save(update_fields=["left_at"])
        try:
            assert self._payload(self.player)["standing"]["memberships"] == []
        finally:
            self.membership.left_at = None
            self.membership.save(update_fields=["left_at"])

    def test_standing_defaults_to_friends_not_self(self) -> None:
        """The only one of the five tiers that does. Apostate's ruling."""
        fresh = CharacterSheetFactory(character=CharacterFactory(db_key="FreshChar"))
        assert fresh.standing_visibility == SheetVisibility.FRIENDS


class TestProfilePictureNull(TestCase):
    """Tests for the profile_picture field when no picture is set."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="NoPic")
        CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def test_profile_picture_null_when_not_set(self) -> None:
        """profile_picture is null when no picture is set."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        assert response.status_code == 200
        assert response.data["profile_picture"] is None


def _seed_house_holding_land(persona) -> None:
    """Put the persona in a house that owns a domain and holds land, for the fixture.

    Its own function so the fixture stays under the statement cap, and seeded at all
    because the domains read joins through membership: with no membership the join
    returns nothing, and the bound would pass without ever measuring the query it
    claims to count (#3901).

    The same reasoning added the grants (#3902): two of them, one held directly and
    one reached through the house, so the keyring's fixed two-query cost is measured
    against rows that actually come back rather than against an empty result. Two
    also proves the cost does not scale with how many places a character can enter.
    """
    house = OrganizationFactory(name="QCHouse")
    region = AreaFactory(level=AreaLevel.COUNTY, name="QCRegion")
    create_domain(area=region, name="QCKeep", owner_org=house)
    OrganizationMembershipFactory(persona=persona, organization=house)

    LocationTenancy.objects.create(
        parent_type=LocationParentType.ROOM,
        room_profile=RoomProfileFactory(area=region),
        tenant_type=HolderType.PERSONA,
        tenant_persona=persona,
        kind=LocationRole.GUEST,
    )
    LocationTenancy.objects.create(
        parent_type=LocationParentType.ROOM,
        room_profile=RoomProfileFactory(area=region),
        tenant_type=HolderType.ORGANIZATION,
        tenant_organization=house,
        kind=LocationRole.TENANT,
    )


class TestCharacterSheetQueryCount(TestCase):
    """Integration test to lock in the query count and catch N+1 regressions.

    Creates a fully-populated character with data in every section, then
    asserts the total number of queries is bounded.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="FullChar")

        # --- Identity / appearance ---
        cls.realm = RealmFactory(name="Arx")
        cls.species = SpeciesFactory(name="Human")
        cls.gender = GenderFactory(key="female", display_name="Female")
        cls.family = FamilyFactory(name="Thrax")
        cls.build = BuildFactory(name="athletic", display_name="Athletic")
        cls.tarot_card = TarotCard.objects.create(
            name="The Star",
            arcana_type=ArcanaType.MAJOR,
            rank=17,
            latin_name="Stella",
        )

        cls.sheet = CharacterSheetFactory(
            character=cls.character,
            matured_years=30,
            withered_years=0,
            concept="Complete character",
            quote="Everything at once.",
            gender=cls.gender,
            species=cls.species,
            heritage=Heritage.objects.create(name="Sleeper"),
            family=cls.family,
            tarot_card=cls.tarot_card,
            origin_realm=cls.realm,
            build=cls.build,
            true_height_inches=68,
            additional_desc="Fully described.",
            background="Full background.",
        )

        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        # --- Profile picture ---
        # Worn, so a look (#4151): only a cropped picture is a profile picture.
        cls.tenure_media = TenureMediaFactory(
            tenure=cls.tenure,
            media__cloudinary_url="https://res.cloudinary.com/test/image/upload/full.jpg",
            crop_x=0,
            crop_y=0,
            crop_width=200,
        )
        cls.roster_entry.profile_picture = cls.tenure_media
        cls.roster_entry.save(update_fields=["profile_picture"])

        # --- Path ---
        cls.path = PathFactory(name="Path of Stars")
        CharacterPathHistoryFactory(character=cls.character.sheet_data, path=cls.path)

        # --- TRUE form with traits ---
        true_form = CharacterFormFactory(character=cls.sheet, form_type=FormType.TRUE)
        hair_trait = FormTraitFactory(name="qc_hair", display_name="Hair Color")
        hair_option = FormTraitOptionFactory(
            trait=hair_trait, name="qc_black", display_name="Black"
        )
        CharacterFormValueFactory(form=true_form, trait=hair_trait, option=hair_option)

        # --- Stats ---
        str_trait = StatTraitFactory(name="Strength")
        CharacterTraitValueFactory(character=cls.character.sheet_data, trait=str_trait, value=30)

        # --- Skills ---
        melee_skill = SkillFactory(name="QCMelee", category=TraitCategory.COMBAT)
        swords_spec = SpecializationFactory(name="QCSwords", parent_skill=melee_skill)
        SkillRatingFactory(character=cls.character.sheet_data, skill=melee_skill, value=20)
        CharacterSpecializationValueFactory(
            character=cls.character.sheet_data, specialization=swords_spec, value=5
        )

        # --- Distinctions ---
        dist = DistinctionFactory(name="QCBrave")
        CharacterDistinctionFactory(character=cls.character.sheet_data, distinction=dist, rank=1)

        # --- An organization holding land (#3901) ---
        _seed_house_holding_land(cls.sheet.primary_persona)

        # --- Magic ---
        resonance = ResonanceFactory(name="QCResolve", affinity=ensure_canonical_affinities()[1])
        gift = GiftFactory(name="QCIronWill")
        gift.resonances.add(resonance)
        technique = TechniqueFactory(name="QCSteelSkin", gift=gift, level=2)
        CharacterGiftFactory(character=cls.sheet, gift=gift)
        CharacterTechniqueFactory(character=cls.sheet, technique=technique)

        motif = MotifFactory(character=cls.sheet, description="Full motif.")
        mr = MotifResonanceFactory(motif=motif, resonance=resonance)
        facet = FacetFactory(name="QCSpider")
        MotifResonanceAssociationFactory(motif_resonance=mr, facet=facet)

        stat_will = StatTraitFactory(name="QCWillpower")
        ritual_skill = SkillFactory(name="QCRitualSkill", category=TraitCategory.COMBAT)
        # Link character to its player account (the account a logged-in puppet has).
        cls.character.db_account = cls.player.account
        cls.character.save(update_fields=["db_account"])
        qc_ritual = RitualFactory(
            execution_kind=RitualExecutionKind.SCENE_ACTION,
            service_function_path="",
            flow=None,
            author_account=cls.player.account,
            known_by=cls.sheet,
        )
        RitualCheckConfigFactory(
            ritual=qc_ritual,
            stat=stat_will,
            skill=ritual_skill,
            primal_resonance=resonance,
        )

        CharacterAuraFactory(
            character=cls.character.sheet_data,
            celestial=Decimal("33.33"),
            primal=Decimal("33.34"),
            abyssal=Decimal("33.33"),
        )

        # --- Goals ---
        CharacterGoalFactory(
            character=cls.character.sheet_data,
            title="QCMastery",
            points=15,
            description="Be the best.",
        )

        # --- Personas ---
        media = MediaFactory(
            player_data=cls.player,
            cloudinary_url="https://res.cloudinary.com/test/guise.jpg",
        )
        identity = CharacterSheetFactory(character=cls.character)
        PersonaFactory(
            character_sheet=identity.character.sheet_data,
            name="FullPersona",
            thumbnail=media,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def test_query_count_bounded(self) -> None:
        """A fully-populated character sheet loads within a bounded query count.

        This test locks in the prefetch strategy. If a new N+1 regression
        is introduced, the query count will increase and this test will fail.

        25 queries breakdown (SharedMemoryModel caching reduces some lookups):
         1-4.  Session management (check, savepoint, insert, release)
         5.    CharacterSheet + select_related (character, identity FKs,
               build, aura, roster_entry, profile_picture__media)
               (The tenures + player_data + account Prefetch is elided: the
               persona save in setUpTestData walks Persona.related_cache_fields
               through roster_entry.current_tenure (#3597), which fills the
               identity-mapped RosterEntry's cached_tenures, and Django skips a
               to_attr prefetch whose attribute already exists.)
         6.    path_history
         7.    the body's form values (traits + options), read by the appearance
               resolver (#5403)
         8.    the body's temporary changes, read by the same resolver
        9.    character trait_values (stats)
        10.    character skill ratings (skill-type trait_values)
        11.    character specialization_values
        12.    character distinctions
        13.    known anima ritual (SCENE_ACTION kind, prefetched via roster_entry, #5280)
        14.    character_gifts (via CharacterSheet)
        15.    gift resonances (nested Prefetch)
        16.    character_techniques (via CharacterSheet)
        17.    motif resonances (nested Prefetch via CharacterSheet)
        18.    motif resonance facet_assignments (nested Prefetch)
        19.    motif resonance style_assignments (nested Prefetch, #2030)
        20.    goals
        21.    personas + thumbnails (via Prefetch select_related)
        22.    the real face's trait descriptors, read fresh by the appearance
               resolver (#5403; a list prefetched onto a cached persona went stale)
        23.    HeightBand range lookup for the coarse band label (#1325; one constant
               query — the band is derived from inches, not stored on the sheet)
        24-26. Session management (savepoint, update, release)
        27.    block gate — one indexed exists() check (#1278, get_object)
        28.    character resonances (CharacterResonanceHandler._by_resonance —
               _build_magic_resonances reads character.resonances for the sheet's
               new resonance-balance sub-section, #2032; the handler's one cached
               query, not a fresh SELECT per resonance)
         29.   form_state + active_fake_overlay (#1272 — the disguise concealment
                prefetch; one select_related join, no extra round-trip when no
                overlay is set)
         30.   character condition_instances prefetch (#2196 — dynamic thumbnail
                resolution; prefetched so resolve_thumbnail() doesn't fire
                per-persona queries in _build_personas)
         31.   aura glimpse_tags prefetch (#2427 — chosen glimpse tags for the
                guided-flow "finish your glimpse" affordance; one join query,
                select_related onto the catalog tag)
         32.   origin_slots prefetch (#2478 — origin-story slot answers for
                the guided-flow "finish your origin story" affordance)
        33-37. technique payload prefetches (#2898, #3682, #4619 — applied
                conditions, removed conditions, damage profiles, capability grants,
                treatments and the morale row, each landing on the cached_property name the effect
                summary reads). Six fixed queries for the whole spellbook, not
                six per technique: the alternative was showing the player a
                technique list that says nothing about what any of the techniques
                do. Treatments joined in #3682 — without the prefetch the summary
                would fall back to the cached_property and pay one query per
                technique for the fifth table.
        38.    technique variants prefetch (#2901 — the resonance-specialized forms
                each known technique offers, select_related onto the resonance that
                labels them). One fixed query, and it carries no payload prefetch of
                its own: each form's effect summary is cached on its TechniqueVariant
                row, so it is built once per variant for the process rather than once
                per sheet read.
        39.    character.threads (CharacterThreadHandler._all, #2901) — which of
                those variants this caster has actually unlocked. A per-Character
                cached handler, so one query however many techniques are known.
        40.    identity vacancy membership prefetch, #3648 (organization_memberships,
                nested inside the same personas Prefetch already fetched for #21, not a
                second top-level lookup): one fixed query for every persona's active,
                vacancy-bearing membership, not one per persona.
        41-42. Actor's Sheet prefetches, #3621 (enemy rows; the Introductions, journal
               entries by kind)
        43.    identity beginnings prefetch, #3898 (the Beginnings the presented profile
               holds — what the sheet means by "Beginning", as distinct from the realm
               the character is from). One query however many origins they hold.
        44-45. the looks strip, #3898/#4151 (every look the character may show): 44 is
               the gallery (the current player's pictures and the character's art,
               with each file and mood selected along), 45 the current player's hides.
               Fixed however many pictures the character has.
        46.    worn prefetch, #3898 (what the character has on, for Physical's Wearing
               block). One query for every piece, with the template and both silhouettes
               selected along with it so the layer walk that decides what shows costs
               nothing further.
        47-48. mentor bond prefetches, #3898 (#1165's Mentor's Vow, both ways round, for
               Ties). Two queries because the two directions are two relations on the
               sheet: 47 is where the character is the sidekick, 48 where they are the
               mentor. Fixed however many bonds they hold.
        49.    the org-domain read, #3901 (the land the character's organizations hold,
               for Estate's Domains block). ONE query, joined from the personas the
               sheet already has rather than prefetched. A prefetch chain was the first
               shape and was wrong twice over: a top-level
               ``personas__organization_memberships`` lookup cannot reuse the
               ``cached_personas`` Prefetch, so Django re-fetched every persona to
               redescend; and nesting it needed a ``to_attr`` on an idmapper parent,
               which ADR-0278 forbids. Fixed however many houses they belong to and
               however much land those houses hold.

               The fixture seeds a house that HOLDS land on purpose. With no membership
               the join returns nothing and the bound would pass without ever measuring
               what it claims to.
        53-54. the keyring, #3902 (every place the character may walk into, for Estate's
               Keyring block). TWO queries: the organization ids their personas belong
               to, then every active grant reaching any of them, directly or through
               those organizations. Fixed however many grants they hold -- the fixture
               seeds one of each holder kind to prove the pair is measured.
        55.    the ties block, #3957 (the cast and the owner's weekly AP total). ONE
               query: the character's active sides, read once by
               ``_active_tie_sides`` and handed to both consumers. This fixture's
               character has no ties, and one query is what that must cost -- the block
               first shipped at four, because ``build_tie_page``'s batched reads (the
               tier ladder above all) fired for an empty page and
               ``_ties_ap_this_week`` ran its SUM whether or not a single side existed.
               ``character_sheets.tests.test_sheet_ties_section`` measures the same
               floor directly, by table, so a regression names itself there too.
        """
        url = f"/api/character-sheets/{self.character.pk}/"
        # +2 (#3621): the Actor's Sheet block prefetches the enemy rows and the
        # Introductions (journal entries by kind).
        # +6 (#3898): the identity beginnings prefetch, the looks strip, the worn
        # pieces and both directions of the mentor bond, per 43-48.
        # +1 (#3901): the org-domain read, per 49.
        # +3 (#3906): the covenant-role prefetch and the two standing reads, per 50-52.
        # The fixture's viewer is the owner, so the gated standing reads DO fire here;
        # a viewer below the tier pays neither.
        # +2 (#3902): the keyring, per 53-54. One query for the organization ids the
        # character's personas belong to, one for every active grant reaching any of
        # them -- directly or through those organizations. FIXED: the fixture seeds two
        # grants of different holder kinds and the pair still costs two queries,
        # however many places a character can walk into.
        # +1 (#3957): the ties block's single sides read, per 55.
        # +1 (#4098 fix round 1): the magic section's known-ultimates read. Not a
        # prefetch (an idmapper-shared CharacterSheet silently skips a to_attr
        # prefetch that already ran once -- an ultimate picked mid-session would
        # never show up on a later GET, reference-idmapper-defeats-to-attr-prefetch)
        # -- one plain `KnownUltimate.objects.filter(character=sheet)` query per
        # build, fired unconditionally. This fixture's character has discovered no
        # ultimates, so AudereThreshold.cached_singleton() is never reached (the
        # sub-builder skips it entirely when the list comes back empty) -- the
        # honest cost here is +1, not +2.
        # +1 (#4619): the technique payload prefetches gained the morale row
        # (TechniqueMoraleEffect), one fixed query for the whole spellbook, folded into
        # 33-37 above. Prefetched without a to_attr so Django's nested-prefetch re-walk
        # finds it in the one-to-one cache instead of querying once per technique.
        # +1 (#4681): the aura's affinity shares (one prefetch, select_related onto the
        # affinity) feed both the magic and the theming section.
        # +0 (#4820): the skills section prices skill bonuses through
        # trait_modifiers_for_sheet, which asks ModifierTarget.get_for_trait for each
        # skill; that is a class-level cache built once per process (every stat read
        # shares it) and cleared by any target save, so it is warmed here rather than
        # counted. With no skill target in this fixture the pass issues no query of
        # its own; a skill with a bonus costs two more plus one per such skill.
        # +1 (#4898): the natural weapons read, owner and staff only. A sheet with none
        # stops at that one query; one with some pays two more (facets, gift origins).
        # +0 (#4921): the combat style rides the sheet's own query (select_related); a
        # sheet with a style pays four more (gear kinds, skill value, Tradition, vows). This
        # fixture's character has none.
        # +1 (#5206): the Bonuses band reads the sheet's modifier rows once; the rank
        # sizes prefetch adds one more only when a row exists, and this fixture has none.
        # +2 (#5206): the band asks which targets equipment reaches, through the
        # character's thread, equipped-item and covenant-role handlers, which this read
        # loads for the band; the fixture holds no thread, worn style or engaged role, so
        # no candidate read follows.
        # +1 (#5206, owner ruling 2026-11-26): the owner's own secrets for Knowledge, one
        # read of the secret shelf (``secrets_owned_by``) with its joins selected.
        ModifierTarget.get_for_trait(
            self.character.sheet_data.trait_values.filter(trait__trait_type=TraitType.SKILL)
            .first()
            .trait
        )
        # +1 (#5283): the Physical page's striking features, one read of the modifiers
        # whose source names a feature.
        # +1 (#5394): the magic check line reads the current Path's stats from
        # ``Path.cached_stats``. A Path is identity-mapped, so this is one query the first
        # time a process reads that Path and none after, until staff save the Path. The
        # style's skill rides the path history prefetch.
        # +1 (#5403): the Eyes, Hair and Skin traits behind the unknown appearance lines.
        # +1 (#5381): the owner's likes and struggles, one read cached on the sheet
        # (``CharacterSheet.quirk_rows``) as the goals are. Neither list asks for a
        # rumor's level unless an entry is a rumor: one more query each when one is.
        # +2 (#5403): the appearance resolver reads the body from ``cached_forms`` and the
        # primary face from ``primary_persona``, each one query the first time a process
        # reads this sheet and none after, so a repeat look reads nothing.
        # +1 (#5614): the owner's mood is every feeling she carries, read from her cached
        # condition handler (``character.conditions``): one query the first time a process
        # reads her conditions and none after. The stored mood word it replaces is gone.
        with self.assertNumQueries(70):
            response = self.client.get(url)
        assert response.status_code == 200
        # Verify all sections are populated
        data = response.data
        assert data["identity"]["name"] == "FullChar"
        assert data["story"]["background"] == "Full background."
        assert len(data["goals"]) == 1
        # 1 explicit persona + 1 primary persona from CharacterSheetFactory
        assert len(data["personas"]) == 2
        assert data["theming"]["aura"] is not None
        assert data["profile_picture"] is not None
        assert data["magic"] is not None


class TestPrefetchCompleteness(TestCase):
    """Per-section zero-query tests for the co-located prefetch declarations.

    Contract: after ``get_character_sheet_queryset()`` fetches the sheet,
    every builder must execute with **zero additional queries**.  If someone
    adds a field that accesses a non-prefetched relation, the specific test
    fails immediately with the query that leaked.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="PrefetchChar")

        cls.realm = RealmFactory(name="PFRealm")
        cls.species = SpeciesFactory(name="PFSpecies")
        cls.gender = GenderFactory(key="pf_neutral", display_name="Neutral")
        cls.family = FamilyFactory(name="PFFamily")
        cls.build = BuildFactory(name="pf_sturdy", display_name="Sturdy")
        cls.tarot_card = TarotCard.objects.create(
            name="PF Tarot",
            arcana_type=ArcanaType.MAJOR,
            rank=1,
            latin_name="PFLatin",
        )

        cls.sheet = CharacterSheetFactory(
            character=cls.character,
            matured_years=28,
            withered_years=0,
            concept="Prefetch test",
            quote="No queries.",
            gender=cls.gender,
            species=cls.species,
            heritage=Heritage.objects.create(name="PFHeritage"),
            family=cls.family,
            tarot_card=cls.tarot_card,
            origin_realm=cls.realm,
            build=cls.build,
            true_height_inches=70,
            additional_desc="Described.",
            background="PF background.",
        )

        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        # Profile picture
        # Worn, so a look (#4151): only a cropped picture is a profile picture.
        cls.tenure_media = TenureMediaFactory(
            tenure=cls.tenure,
            media__cloudinary_url="https://res.cloudinary.com/test/pf.jpg",
            crop_x=0,
            crop_y=0,
            crop_width=200,
        )
        cls.roster_entry.profile_picture = cls.tenure_media
        cls.roster_entry.save(update_fields=["profile_picture"])

        # Path
        cls.path = PathFactory(name="PF Path")
        CharacterPathHistoryFactory(character=cls.character.sheet_data, path=cls.path)

        # TRUE form with traits
        true_form = CharacterFormFactory(character=cls.sheet, form_type=FormType.TRUE)
        hair_trait = FormTraitFactory(name="pf_hair", display_name="Hair")
        hair_option = FormTraitOptionFactory(
            trait=hair_trait, name="pf_brown", display_name="Brown"
        )
        CharacterFormValueFactory(form=true_form, trait=hair_trait, option=hair_option)

        # Stats
        str_trait = StatTraitFactory(name="PFStrength")
        CharacterTraitValueFactory(character=cls.character.sheet_data, trait=str_trait, value=25)

        # Skills + specializations
        melee_skill = SkillFactory(name="PFMelee", category=TraitCategory.COMBAT)
        swords_spec = SpecializationFactory(name="PFSwords", parent_skill=melee_skill)
        SkillRatingFactory(character=cls.character.sheet_data, skill=melee_skill, value=15)
        CharacterSpecializationValueFactory(
            character=cls.character.sheet_data, specialization=swords_spec, value=5
        )

        # Distinctions
        dist = DistinctionFactory(name="PFBrave")
        CharacterDistinctionFactory(character=cls.character.sheet_data, distinction=dist, rank=1)

        # Magic: gifts, techniques, motif, anima ritual, aura
        resonance = ResonanceFactory(name="PFResolve", affinity=ensure_canonical_affinities()[1])
        gift = GiftFactory(name="PFGift")
        gift.resonances.add(resonance)
        technique = TechniqueFactory(name="PFTech", gift=gift, level=1)
        CharacterGiftFactory(character=cls.sheet, gift=gift)
        CharacterTechniqueFactory(character=cls.sheet, technique=technique)

        motif = MotifFactory(character=cls.sheet, description="PF motif.")
        mr = MotifResonanceFactory(motif=motif, resonance=resonance)
        facet = FacetFactory(name="PFFacet")
        MotifResonanceAssociationFactory(motif_resonance=mr, facet=facet)

        stat_will = StatTraitFactory(name="PFWill")
        ritual_skill = SkillFactory(name="PFRitSkill", category=TraitCategory.COMBAT)
        # Link character to its player account (the account a logged-in puppet has).
        cls.character.db_account = cls.player.account
        cls.character.save(update_fields=["db_account"])
        pf_ritual = RitualFactory(
            execution_kind=RitualExecutionKind.SCENE_ACTION,
            service_function_path="",
            flow=None,
            author_account=cls.player.account,
            known_by=cls.sheet,
        )
        RitualCheckConfigFactory(
            ritual=pf_ritual,
            stat=stat_will,
            skill=ritual_skill,
            primal_resonance=resonance,
        )

        CharacterAuraFactory(
            character=cls.character.sheet_data,
            celestial=Decimal("33.33"),
            primal=Decimal("33.34"),
            abyssal=Decimal("33.33"),
        )

        # Goals
        CharacterGoalFactory(
            character=cls.character.sheet_data,
            title="PFMastery",
            points=10,
        )

        # Guises
        media = MediaFactory(
            player_data=cls.player,
            cloudinary_url="https://res.cloudinary.com/test/pfguise.jpg",
        )

        pf_identity = CharacterSheetFactory(character=cls.character)
        PersonaFactory(
            character_sheet=pf_identity.character.sheet_data,
            name="PFPersona",
            thumbnail=media,
        )

    def _get_sheet(self) -> CharacterSheet:
        """Fetch a single sheet with all prefetches populated."""
        return get_character_sheet_queryset().get(pk=self.sheet.pk)

    def test_can_edit_tenure_walk_zero_queries(self) -> None:
        """Walking cached_tenures requires no additional queries."""
        sheet = self._get_sheet()
        roster_entry = sheet.roster_entry
        with self.assertNumQueries(0):
            list(roster_entry.cached_tenures)  # type: ignore[attr-defined]

    def test_identity_zero_queries(self) -> None:
        sheet = self._get_sheet()
        with self.assertNumQueries(0):
            _build_identity(sheet)

    def test_appearance_eight_queries(self) -> None:
        # 6 queries, each constant whatever the form or trait count: the body's form values,
        # its temporary changes and the face's trait descriptors (#5403, the one appearance
        # resolver, which reads the rows fresh), the HeightBand range lookup for the coarse
        # band label (#1325), the striking features (#5283), and the Eyes, Hair and Skin
        # traits behind the unknown lines (#5403). A sheet with those traits authored and
        # a shown species pays one more for the parts that species has. Two more fill the
        # sheet's cached lists the first time (#5403): its forms (``cached_forms``) and its
        # primary face (``primary_persona``); a repeat read pays neither.
        sheet = self._get_sheet()
        with self.assertNumQueries(8):
            _build_appearance(sheet, reveal_identity=True, privileged=True)

    def test_stats_zero_queries(self) -> None:
        sheet = self._get_sheet()
        with self.assertNumQueries(0):
            _build_stats(sheet)

    def test_skills_zero_queries(self) -> None:
        sheet = self._get_sheet()
        # The skill targets' trait cache is per process and warmed by any stat read
        # (#4820); with no skill target the bonus pass then issues no query of its own.
        ModifierTarget.get_for_trait(
            self.character.sheet_data.trait_values.filter(trait__trait_type=TraitType.SKILL)
            .first()
            .trait
        )
        with self.assertNumQueries(0):
            _build_skills(sheet)

    def test_path_detail_zero_queries(self) -> None:
        sheet = self._get_sheet()
        with self.assertNumQueries(0):
            _build_path_detail(sheet)

    def test_distinctions_zero_queries(self) -> None:
        sheet = self._get_sheet()
        with self.assertNumQueries(0):
            _build_distinctions(sheet, privileged=True)

    def test_magic_zero_queries(self) -> None:
        sheet = self._get_sheet()
        # 5 queries (the anima ritual's skill name used to cost one more, a Skill's
        # Trait; a skill is the Trait itself since #5008):
        #   1. character_scene_action_rituals(sheet.pk) (#5280) - the anima ritual is read
        #      by one plain query, not a ``to_attr`` prefetch onto the idmapper-shared
        #      RosterEntry, which would hide a ritual created later in the same process.
        #   2. character.resonances (CharacterResonanceHandler._by_resonance, #2032) —
        #      _build_magic_resonances reads the character's claimed CharacterResonance
        #      rows via the handler; not part of _MAGIC_PREFETCH_RELATED (a per-Character
        #      handler, not a CharacterSheet-rooted prefetch), so it costs its one cached
        #      query here — not an N+1, since the handler is called once.
        #   3. character.threads (CharacterThreadHandler._all, #2901) —
        #      available_technique_forms reads the caster's threads to decide which
        #      forms of each known technique are reachable. Same shape as (2): a
        #      per-Character cached handler rather than a CharacterSheet-rooted
        #      prefetch, so it costs exactly one query however many techniques the
        #      spellbook holds. The per-form effect summaries are cached on their
        #      own TechniqueVariant rows and the variants themselves are prefetched,
        #      so nothing else here scales with technique or variant count.
        #   4. KnownUltimate.objects.filter(character=sheet) (#4098 fix round 1) —
        #      _build_magic_ultimates deliberately is NOT a ``to_attr`` prefetch: an
        #      idmapper-shared CharacterSheet silently skips a to_attr prefetch that
        #      already ran once (reference-idmapper-defeats-to-attr-prefetch), which
        #      would hide an ultimate picked mid-session. One plain query per build
        #      instead, fired unconditionally since there is no cached list to check
        #      first. This fixture's character knows no ultimates, so
        #      AudereThreshold.objects.cached_singleton() is never reached (the
        #      sub-builder skips it entirely when the known-ultimates list is empty —
        #      it would cost a query only on its first call ever for a row that's
        #      missing, since ``.first()`` bypasses the identity map; a later call, or
        #      any call once a row has been found once, is free).
        #   (#4099 — re-pinned, not raised): the hold's own name/description/price
        #      ride the existing character_techniques prefetch (added select_related
        #      columns, no new query), and next_perks_by_technique and
        #      technique_perks_by_technique share query (3)'s cached character.threads
        #      handler — this fixture's character holds no TECHNIQUE thread, so both
        #      return {} before reading any catalog or holding table.
        #   5. Path.cached_stats (#5394) - the magic check line names the current Path's
        #      stats. The list is kept on the identity-mapped Path, so it costs this one
        #      query the first time a process reads that Path and nothing after, until
        #      staff save the Path. It is one read for the sheet's one current Path.
        with self.assertNumQueries(5):
            _build_magic(sheet)

    def test_story_zero_queries(self) -> None:
        sheet = self._get_sheet()
        # The origin rows are a cached handler on the sheet (ADR-0278, #4124): prime it
        # the way the serializer's first read does, then the build is query-free.
        sheet.origin_slot_rows  # noqa: B018 - priming the handler is the point
        with self.assertNumQueries(0):
            _build_story(sheet=sheet, bio_profile=sheet.true_profile)

    def test_goals_one_query_then_cached(self) -> None:
        """Goals are a cached handler on the sheet (ADR-0278, #4106): one query the first
        time, none after, and a goal's own save clears it."""
        from world.goals.factories import CharacterGoalFactory

        sheet = self._get_sheet()
        with self.assertNumQueries(1):
            _build_goals(sheet)
        with self.assertNumQueries(0):
            _build_goals(sheet)
        before = len(_build_goals(sheet))
        CharacterGoalFactory(character=sheet, title="A new aim", points=1)
        self.assertEqual(len(_build_goals(sheet)), before + 1)

    def test_personas_zero_queries(self) -> None:
        sheet = self._get_sheet()
        with self.assertNumQueries(0):
            _build_personas(sheet)

    def test_theming_zero_queries(self) -> None:
        sheet = self._get_sheet()
        with self.assertNumQueries(0):
            _build_theming(sheet)

    def test_profile_picture_zero_queries(self) -> None:
        sheet = self._get_sheet()
        with self.assertNumQueries(0):
            _build_profile_picture(sheet, face=None, shows_real_face=True)


class TestCurrentResidenceField(TestCase):
    """Tests for current_residence field in CharacterSheet serializer."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a character with optional residence."""
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="ResidenceChar")
        cls.sheet = CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.player.account)

    def test_current_residence_null_in_response(self) -> None:
        """current_residence is null when no residence is set."""
        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data["current_residence"])

    def test_current_residence_set_in_response(self) -> None:
        """current_residence is {id, name} when a residence is set."""
        from evennia_extensions.factories import RoomProfileFactory

        rp = RoomProfileFactory()
        rp.objectdb.db_key = "Grand Hall"
        rp.objectdb.save(update_fields=["db_key"])

        self.sheet.current_residence = rp
        self.sheet.save(update_fields=["current_residence"])

        url = f"/api/character-sheets/{self.character.pk}/"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["current_residence"],
            {"id": rp.pk, "name": "Grand Hall"},
        )


class TestMoodPrivacy(TestCase):
    """Owner/staff-only visibility for the mood (#2994, #5614 — INTERNAL, never rendered to
    observers; mirrors ``TestDistinctionsPrivacy``'s owner-vs-foreign shape). The mood is the
    word of every feeling she carries; here one feeling with depth.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="MoodPrivacyChar")
        wariness = ConditionTemplateFactory(name="Wary Heart", is_visible_to_others=False)
        cls.mood = MoodOptionFactory(name="Guarded", condition=wariness, fatigue_category="mental")
        cls.sheet = CharacterSheetFactory(character=cls.character)
        ConditionInstanceFactory(target=cls.character, condition=wariness)
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        # Foreign viewer: authenticated account with no tenure on this character.
        cls.foreign_player = PlayerDataFactory()

    def _get_identity(self, account) -> dict:
        client = APIClient()
        client.force_authenticate(user=account)
        url = f"/api/character-sheets/{self.character.pk}/"
        response = client.get(url)
        assert response.status_code == 200
        return response.data["identity"]

    def test_owner_sees_the_mood(self) -> None:
        identity = self._get_identity(self.player.account)
        assert identity["mood"] == ["Guarded"]

    def test_staff_sees_the_mood(self) -> None:
        staff_player = PlayerDataFactory()
        staff_player.account.is_staff = True
        staff_player.account.save(update_fields=["is_staff"])
        identity = self._get_identity(staff_player.account)
        assert identity["mood"] == ["Guarded"]

    def test_foreign_viewer_never_sees_the_mood(self) -> None:
        identity = self._get_identity(self.foreign_player.account)
        assert identity["mood"] == []


class TestWorshipSincerePrivacy(TestCase):
    """Owner/staff-only visibility for the heart-vs-lip-service inward truth (#2361).

    Mirrors ``TestCurrentMoodPrivacy``'s owner-vs-staff-vs-foreign shape — the
    public record (``worship``) shows the public act to everyone; only the
    inward truth (``worship_sincere``) is gated.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="WorshipPrivacyChar")
        cls.being = WorshippedBeingFactory(name="The Hollow Flame")
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.sheet = cls.roster_entry.character_sheet
        WorshipDeclaration.objects.create(
            character_sheet=cls.sheet, public_being=cls.being, public_is_sincere=False
        )
        RosterTenureFactory(
            player_data=cls.player,
            roster_entry=cls.roster_entry,
            player_number=1,
        )

        # Foreign viewer: authenticated account with no tenure on this character.
        cls.foreign_player = PlayerDataFactory()

    def _get_identity(self, account) -> dict:
        client = APIClient()
        client.force_authenticate(user=account)
        url = f"/api/character-sheets/{self.character.pk}/"
        response = client.get(url)
        assert response.status_code == 200
        return response.data["identity"]

    def test_public_worship_visible_to_everyone(self) -> None:
        """The public act (which being) is never gated — only sincerity is."""
        identity = self._get_identity(self.foreign_player.account)
        assert identity["worship"] == {"id": self.being.pk, "name": "The Hollow Flame"}

    def test_owner_sees_worship_sincere(self) -> None:
        identity = self._get_identity(self.player.account)
        assert identity["worship_sincere"] is False

    def test_staff_sees_worship_sincere(self) -> None:
        staff_player = PlayerDataFactory()
        staff_player.account.is_staff = True
        staff_player.account.save(update_fields=["is_staff"])
        identity = self._get_identity(staff_player.account)
        assert identity["worship_sincere"] is False

    def test_foreign_viewer_never_sees_worship_sincere(self) -> None:
        identity = self._get_identity(self.foreign_player.account)
        assert identity["worship_sincere"] is None


@tag("postgres")
class TestEstateKeyring(TestCase):
    """Estate's Keyring (#3902): every place they may walk into, and on whose say-so.

    The discovery read. A friend hands this character a key and nothing else on the
    sheet could say the house exists, so the next player of the character never learns
    it; a family keep reached through an organization has the same problem and is the
    same row, differing only in what ``through`` says.

    Postgres, because the grant lookup composes the ``AreaClosure`` cascade.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = PlayerDataFactory()
        cls.stranger = PlayerDataFactory()
        cls.character = CharacterFactory(db_key="KeyringChar")
        cls.sheet = CharacterSheetFactory(character=cls.character)
        cls.roster_entry = RosterEntryFactory(character_sheet=cls.sheet)
        RosterTenureFactory(player_data=cls.player, roster_entry=cls.roster_entry, player_number=1)
        cls.persona = cls.sheet.primary_persona

        cls.ward = AreaFactory(level=AreaLevel.COUNTY, name="The Lantern Ward")
        cls.friends_house = RoomProfileFactory(area=cls.ward)
        cls.friends_house.objectdb.db_key = "The Pawnshop Back Room"
        cls.friends_house.objectdb.save()
        cls.host = PersonaFactory()
        LocationTenancy.objects.create(
            parent_type=LocationParentType.ROOM,
            room_profile=cls.friends_house,
            tenant_type=HolderType.PERSONA,
            tenant_persona=cls.persona,
            kind=LocationRole.GUEST,
            granted_by=cls.host,
        )

        # The family keep, reached through the house rather than held personally.
        cls.house = OrganizationFactory(name="House du Verane")
        OrganizationMembershipFactory(persona=cls.persona, organization=cls.house)
        cls.keep = RoomProfileFactory(area=cls.ward)
        cls.keep.objectdb.db_key = "Thornmere Keep"
        cls.keep.objectdb.save()
        LocationTenancy.objects.create(
            parent_type=LocationParentType.ROOM,
            room_profile=cls.keep,
            tenant_type=HolderType.ORGANIZATION,
            tenant_organization=cls.house,
            kind=LocationRole.TENANT,
        )

    def setUp(self) -> None:
        self.client = APIClient()

    def _keyring(self, player) -> list[dict]:
        self.client.force_authenticate(user=player.account)
        response = self.client.get(f"/api/character-sheets/{self.character.pk}/")
        assert response.status_code == 200
        return response.data["keyring"]

    def test_a_guest_key_names_the_place_the_rung_and_who_gave_it(self) -> None:
        rows = {row["place"]: row for row in self._keyring(self.player)}
        key = rows["The Pawnshop Back Room"]
        assert key["rung"] == "Guest"
        assert key["where"] == "The Lantern Ward"
        assert key["through"] == ""
        assert key["granted_by"] == self.host.name

    def test_an_org_held_grant_says_which_organization_reaches_it(self) -> None:
        """The other half of discovery: a new player learns their family holds a keep."""
        rows = {row["place"]: row for row in self._keyring(self.player)}
        keep = rows["Thornmere Keep"]
        assert keep["rung"] == "Tenant"
        assert keep["through"] == "House du Verane"
        # Nobody handed it over -- the organization holds it.
        assert keep["granted_by"] == ""

    def test_a_stranger_gets_no_keyring_at_all(self) -> None:
        """Estate is owner and staff only, and the keyring is part of Estate."""
        assert self._keyring(self.stranger) == []

    def test_an_expired_grant_leaves_the_keyring(self) -> None:
        LocationTenancy.objects.filter(tenant_persona=self.persona).update_with_reason(
            reason="test fixture: simulate stale row",
            ends_at=timezone.now() - timedelta(days=1),
        )
        places = {row["place"] for row in self._keyring(self.player)}
        assert "The Pawnshop Back Room" not in places
        # The org-held keep is untouched by the persona grant expiring.
        assert "Thornmere Keep" in places

    def test_leaving_the_house_drops_the_keep_from_the_keyring(self) -> None:
        OrganizationMembership.objects.filter(persona=self.persona).update_with_reason(
            reason="test fixture: simulate stale row",
            left_at=timezone.now(),
        )
        places = {row["place"] for row in self._keyring(self.player)}
        assert "Thornmere Keep" not in places
        assert "The Pawnshop Back Room" in places
