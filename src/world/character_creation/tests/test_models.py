"""
Tests for character creation models.
"""

from django.test import TestCase
from evennia.accounts.models import AccountDB

from evennia_extensions.factories import AccountFactory
from world.character_creation.constants import (
    REQUIRED_STATS,
    STAT_CREATION_BUDGET,
    STAT_DEFAULT_VALUE,
)
from world.character_creation.factories import (
    BeginningsFactory,
    CharacterDraftFactory,
    StartingAreaFactory,
)
from world.character_creation.models import (
    CharacterDraft,
    StartingArea,
)
from world.classes.factories import PathFactory
from world.classes.models import PathStage
from world.distinctions.factories import DistinctionEffectFactory, DistinctionFactory
from world.forms.factories import BuildFactory, HeightBandFactory
from world.magic.factories import TraditionFactory
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.realms.models import Realm
from world.species.factories import LanguageFactory, SpeciesFactory, SubspeciesFactory
from world.traits.models import Trait, TraitType


class GetStartingRoomFallbackTests(TestCase):
    """CharacterDraft.get_starting_room() loud-fallback branch (#2121)."""

    def test_returns_beginnings_override_first(self) -> None:
        from evennia_extensions.factories import ObjectDBFactory

        room = ObjectDBFactory(db_typeclass_path="typeclasses.rooms.Room")
        beginnings = BeginningsFactory(starting_room_override=room.room_profile)
        draft = CharacterDraftFactory(selected_beginnings=beginnings)
        self.assertEqual(draft.get_starting_room(), room)

    def test_returns_starting_area_default_second(self) -> None:
        from evennia_extensions.factories import ObjectDBFactory

        room = ObjectDBFactory(db_typeclass_path="typeclasses.rooms.Room")
        area = StartingAreaFactory(default_starting_room=room.room_profile)
        draft = CharacterDraftFactory(selected_area=area, selected_beginnings=None)
        self.assertEqual(draft.get_starting_room(), room)

    def test_falls_back_to_canonical_seeded_room_when_unwired(self) -> None:
        """No Beginnings override, no StartingArea default -> the seeded fallback."""
        from world.seeds.character_creation import ensure_canonical_fallback_room

        fallback_room = ensure_canonical_fallback_room()
        area = StartingAreaFactory(default_starting_room=None)
        draft = CharacterDraftFactory(selected_area=area, selected_beginnings=None)

        self.assertEqual(draft.get_starting_room(), fallback_room)

    def test_returns_none_when_fallback_room_not_yet_seeded(self) -> None:
        """Never raises — a config gap the player can't fix degrades to None."""
        area = StartingAreaFactory(default_starting_room=None)
        draft = CharacterDraftFactory(selected_area=area, selected_beginnings=None)

        self.assertIsNone(draft.get_starting_room())

    def test_fallback_survives_a_staff_rename_of_the_room(self) -> None:
        """Found by the reserved fixture identity, not the seeded name (#3818).

        The reviewer renamed the seeded room "City Center" in the Atlas; a
        by-name lookup then missed and every unwired draft spawned nowhere.
        """
        from world.seeds.character_creation import ensure_canonical_fallback_room

        fallback_room = ensure_canonical_fallback_room()
        fallback_room.key = "City Center"
        fallback_room.save()
        area = StartingAreaFactory(default_starting_room=None)
        draft = CharacterDraftFactory(selected_area=area, selected_beginnings=None)

        self.assertEqual(draft.get_starting_room(), fallback_room)

    def test_resolver_falls_back_to_the_seeded_name_for_a_room_without_the_key(self) -> None:
        """A room seeded before the fixture key existed is still found by name."""
        from evennia.utils import create as evennia_create

        from world.character_creation.constants import FALLBACK_STARTING_ROOM_KEY
        from world.character_creation.services import resolve_fallback_starting_room

        room = evennia_create.create_object(
            typeclass="typeclasses.rooms.Room", key=FALLBACK_STARTING_ROOM_KEY, nohome=True
        )
        self.assertEqual(resolve_fallback_starting_room(), room)

    def test_default_starting_room_is_room_profile_and_resolves_to_objectdb(self) -> None:
        """StartingArea.default_starting_room is a RoomProfile FK (#2448); resolves to ObjectDB."""
        from evennia.utils import create as evennia_create

        room = evennia_create.create_object(
            typeclass="typeclasses.rooms.Room", key="Spawn Plaza", nohome=True
        )
        area = StartingAreaFactory(default_starting_room=room.room_profile)
        draft = CharacterDraftFactory(selected_area=area, selected_beginnings=None)
        self.assertEqual(draft.get_starting_room().pk, room.pk)


class EnsureCanonicalFallbackRoomAuthoredTests(TestCase):
    """ensure_canonical_fallback_room() marks its room AUTHORED with a reserved key (#2448)."""

    def test_fallback_room_profile_is_authored_with_reserved_key(self) -> None:
        from world.areas.constants import GridOrigin
        from world.character_creation.constants import FALLBACK_STARTING_ROOM_FIXTURE_KEY
        from world.seeds.character_creation import ensure_canonical_fallback_room

        room = ensure_canonical_fallback_room()
        profile = room.room_profile
        self.assertEqual(profile.origin, GridOrigin.AUTHORED)
        self.assertEqual(profile.fixture_key, FALLBACK_STARTING_ROOM_FIXTURE_KEY)

    def test_rerun_reuses_a_renamed_room_instead_of_minting_another(self) -> None:
        """The seeder finds its room by fixture identity, so a rename is not a miss (#3818)."""
        from evennia.objects.models import ObjectDB

        from world.character_creation.constants import FALLBACK_STARTING_ROOM_KEY
        from world.seeds.character_creation import ensure_canonical_fallback_room

        room = ensure_canonical_fallback_room()
        room.key = "City Center"
        room.save()

        again = ensure_canonical_fallback_room()

        self.assertEqual(again.pk, room.pk)
        self.assertEqual(again.key, "City Center")
        self.assertFalse(ObjectDB.objects.filter(db_key=FALLBACK_STARTING_ROOM_KEY).exists())

    def test_never_clobbers_staff_edited_fixture_key(self) -> None:
        """A staff-edited fixture_key is never overwritten on re-run."""
        from world.seeds.character_creation import ensure_canonical_fallback_room

        room = ensure_canonical_fallback_room()
        profile = room.room_profile
        profile.fixture_key = "staff/custom-key"
        profile.save(update_fields=["fixture_key"])

        room_again = ensure_canonical_fallback_room()
        profile.refresh_from_db()
        self.assertEqual(room_again.pk, room.pk)
        self.assertEqual(profile.fixture_key, "staff/custom-key")


class AppearanceStageCompletionTest(TestCase):
    """Test appearance stage completion logic."""

    @classmethod
    def setUpTestData(cls):
        cls.account = AccountFactory()
        cls.height_band = HeightBandFactory(
            name="test_average", min_inches=68, max_inches=71, is_cg_selectable=True
        )
        cls.build = BuildFactory(name="test_athletic", is_cg_selectable=True)

    def test_appearance_incomplete_without_all_fields(self):
        """Test appearance is incomplete when missing required fields."""
        draft = CharacterDraftFactory(account=self.account)
        completion = draft.get_stage_completion()
        self.assertFalse(completion[CharacterDraft.Stage.APPEARANCE])

    def test_appearance_incomplete_without_age(self):
        """Test appearance is incomplete when age is missing."""
        draft = CharacterDraftFactory(
            account=self.account,
            age=None,
            height_band=self.height_band,
            height_inches=70,
            build=self.build,
        )
        completion = draft.get_stage_completion()
        self.assertFalse(completion[CharacterDraft.Stage.APPEARANCE])

    def test_appearance_incomplete_without_height_band(self):
        """Test appearance is incomplete when height_band is missing."""
        draft = CharacterDraftFactory(
            account=self.account,
            age=25,
            birthday_month=6,
            birthday_day=12,
            height_band=None,
            height_inches=70,
            build=self.build,
        )
        completion = draft.get_stage_completion()
        self.assertFalse(completion[CharacterDraft.Stage.APPEARANCE])

    def test_appearance_incomplete_without_height_inches(self):
        """Test appearance is incomplete when height_inches is missing."""
        draft = CharacterDraftFactory(
            account=self.account,
            age=25,
            birthday_month=6,
            birthday_day=12,
            height_band=self.height_band,
            height_inches=None,
            build=self.build,
        )
        completion = draft.get_stage_completion()
        self.assertFalse(completion[CharacterDraft.Stage.APPEARANCE])

    def test_appearance_incomplete_without_build(self):
        """Test appearance is incomplete when build is missing."""
        draft = CharacterDraftFactory(
            account=self.account,
            age=25,
            birthday_month=6,
            birthday_day=12,
            height_band=self.height_band,
            height_inches=70,
            build=None,
        )
        completion = draft.get_stage_completion()
        self.assertFalse(completion[CharacterDraft.Stage.APPEARANCE])

    def test_appearance_complete_with_all_fields(self):
        """Test appearance is complete when all fields are set."""
        draft = CharacterDraftFactory(
            account=self.account,
            age=25,
            birthday_month=6,
            birthday_day=12,
            height_band=self.height_band,
            height_inches=70,
            build=self.build,
        )
        completion = draft.get_stage_completion()
        self.assertTrue(completion[CharacterDraft.Stage.APPEARANCE])


class CharacterDraftStatsValidationTests(TestCase):
    """Test stat allocation on the 10-50 scale (steps of 10) and the budget system."""

    def setUp(self):
        """Set up test data."""
        self.account = AccountDB.objects.create(username="testuser")

        # Create starting area with realm
        self.realm = Realm.objects.create(
            name="Test Realm",
            description="Test realm",
        )
        self.area = StartingArea.objects.create(
            name="Test Area",
            description="Test area",
            realm=self.realm,
            access_level=StartingArea.AccessLevel.ALL,
        )

        self.draft = CharacterDraft.objects.create(
            account=self.account,
            selected_area=self.area,
        )

        # Ensure all 12 primary stats exist
        for name in REQUIRED_STATS:
            Trait.objects.get_or_create(
                name=name,
                defaults={
                    "trait_type": TraitType.STAT,
                    "description": f"{name.capitalize()} stat",
                },
            )

    def _all_stats_at(self, value: int) -> dict[str, int]:
        """Helper: return all 12 stats set to the given value."""
        return dict.fromkeys(REQUIRED_STATS, value)

    def _budget_balanced_stats(self) -> dict[str, int]:
        """Helper: return stats that sum to the creation budget (350, #5223)."""
        # Eleven at 30 and one at 20 = 350
        stats = self._all_stats_at(30)
        stats[next(iter(stats))] = 20
        assert sum(stats.values()) == STAT_CREATION_BUDGET
        return stats

    # --- calculate_stat_budget ---

    def test_calculate_stat_budget_no_bonuses(self):
        """Budget is the creation budget, 350, with no bonuses (#5223)."""
        assert self.draft.calculate_stat_budget() == STAT_CREATION_BUDGET == 350

    # --- calculate_points_remaining ---

    def test_calculate_points_remaining_no_stats(self):
        """No stats allocated leaves the budget less the default spread: 350 - 240 (#5223)."""
        remaining = self.draft.calculate_points_remaining()
        assert remaining == 110

    def test_calculate_points_remaining_all_at_default(self):
        """All stats at the default leave 110 to place, as an unsaved draft does (#5223)."""
        self.draft.draft_data = {"stats": self._all_stats_at(STAT_DEFAULT_VALUE)}
        self.draft.save()
        assert self.draft.calculate_points_remaining() == 110

    def test_calculate_points_remaining_whole_budget_placed(self):
        """Stats that sum to the budget leave nothing."""
        self.draft.draft_data = {"stats": self._budget_balanced_stats()}
        self.draft.save()
        assert self.draft.calculate_points_remaining() == 0

    def test_calculate_points_remaining_redistributed(self):
        """Moving a point between two stats leaves the remainder as it was."""
        stats = self._budget_balanced_stats()
        # Move one stat point (10) from first stat to second
        stat_names = list(stats.keys())
        stats[stat_names[0]] -= 10
        stats[stat_names[1]] += 10
        self.draft.draft_data = {"stats": stats}
        self.draft.save()
        assert self.draft.calculate_points_remaining() == 0

    def test_calculate_points_remaining_under_allocated(self):
        """Under-allocated stats return positive remaining."""
        stats = self._all_stats_at(10)  # 12 * 10 = 120, budget = 350, remaining = 230
        self.draft.draft_data = {"stats": stats}
        self.draft.save()
        assert self.draft.calculate_points_remaining() == 230

    def test_calculate_points_remaining_over_allocated(self):
        """Over-allocated stats return negative remaining."""
        stats = self._all_stats_at(30)  # 12 * 30 = 360, budget = 350, remaining = -10
        self.draft.draft_data = {"stats": stats}
        self.draft.save()
        assert self.draft.calculate_points_remaining() == -10

    # --- Validation via _is_attributes_complete ---

    def test_validation_missing_stats(self):
        """Validation fails with missing stats."""
        self.draft.draft_data = {"stats": {"strength": 20, "agility": 20}}
        self.draft.save()
        assert not self.draft._is_attributes_complete()

    def test_validation_stat_below_min(self):
        """Validation fails with stat below minimum (1)."""
        stats = self._budget_balanced_stats()
        stat_names = list(stats.keys())
        stats[stat_names[0]] = 0  # Below STAT_MIN_VALUE
        self.draft.draft_data = {"stats": stats}
        self.draft.save()
        assert not self.draft._is_attributes_complete()

    def test_validation_stat_above_max(self):
        """Validation fails with stat above maximum (5)."""
        stats = self._budget_balanced_stats()
        stat_names = list(stats.keys())
        stats[stat_names[0]] = 6  # Above STAT_MAX_VALUE
        self.draft.draft_data = {"stats": stats}
        self.draft.save()
        assert not self.draft._is_attributes_complete()

    def test_validation_non_integer_value(self):
        """Validation fails with non-integer values."""
        stats = self._budget_balanced_stats()
        stat_names = list(stats.keys())
        stats[stat_names[0]] = 2.5
        self.draft.draft_data = {"stats": stats}
        self.draft.save()
        assert not self.draft._is_attributes_complete()

    def test_validation_points_remaining_positive(self):
        """Validation fails when points remaining > 0."""
        stats = self._all_stats_at(1)  # Under budget
        self.draft.draft_data = {"stats": stats}
        self.draft.save()
        assert not self.draft._is_attributes_complete()

    def test_validation_over_budget(self):
        """Validation fails when over budget."""
        stats = self._all_stats_at(3)  # Over budget
        self.draft.draft_data = {"stats": stats}
        self.draft.save()
        assert not self.draft._is_attributes_complete()

    def test_validation_all_valid(self):
        """Validation passes: all 12 stats present, each 1-5, sum == budget."""
        stats = self._budget_balanced_stats()
        self.draft.draft_data = {"stats": stats}
        self.draft.save()
        assert self.draft._is_attributes_complete()

    def test_stage_completion_includes_attributes(self):
        """Stage completion dict includes attributes stage."""
        stats = self._budget_balanced_stats()
        self.draft.draft_data = {"stats": stats}
        self.draft.save()
        stage_completion = self.draft.get_stage_completion()
        assert CharacterDraft.Stage.ATTRIBUTES in stage_completion
        assert stage_completion[CharacterDraft.Stage.ATTRIBUTES] is True

    def test_stage_completion_has_no_distinctions_stage(self):
        """The Distinctions stage is retired (#3675): 4 is not a Stage member any more."""
        stage_completion = self.draft.get_stage_completion()
        assert 4 not in stage_completion

    def test_over_budget_shows_on_final_touches(self):
        """Final Touches is the purse check now: over budget blocks it (#3675)."""
        self.draft.draft_data = {
            "distinctions": [{"distinction_name": "Extravagant Claim", "cost": 500}]
        }
        self.draft.save()
        assert self.draft.calculate_cg_points_remaining() < 0
        stage_completion = self.draft.get_stage_completion()
        assert stage_completion[CharacterDraft.Stage.FINAL_TOUCHES] is False

    # --- calculate_final_stats ---

    def test_calculate_final_stats_returns_allocated_values(self):
        """calculate_final_stats returns stats as stored (10-50), no bonuses on top."""
        stats = self._budget_balanced_stats()
        stat_names = list(stats.keys())
        stats[stat_names[0]] = 1
        stats[stat_names[1]] = 3
        self.draft.draft_data = {"stats": stats}
        self.draft.save()
        final = self.draft.calculate_final_stats()
        assert final[stat_names[0]] == 1
        assert final[stat_names[1]] == 3
        # Unset stats should get default value
        for name in REQUIRED_STATS:
            assert name in final

    def test_calculate_final_stats_defaults_for_missing(self):
        """Missing stats default to STAT_DEFAULT_VALUE."""
        self.draft.draft_data = {"stats": {}}
        self.draft.save()
        final = self.draft.calculate_final_stats()
        for name in REQUIRED_STATS:
            assert final[name] == STAT_DEFAULT_VALUE


class BeginningsModelTests(TestCase):
    """Test Beginnings model."""

    @classmethod
    def setUpTestData(cls):
        cls.area = StartingAreaFactory(name="Test Area")
        cls.species = SpeciesFactory(name="TestSpecies")

    def test_beginnings_creation(self):
        """Test basic Beginnings model creation."""
        beginnings = BeginningsFactory(
            name="Normal Upbringing",
            description="Raised in the city with conventional background.",
            starting_area=self.area,
        )
        assert beginnings.name == "Normal Upbringing"
        assert beginnings.starting_area == self.area
        assert beginnings.is_active is True
        assert beginnings.grants_species_languages is True
        assert beginnings.social_rank == 0
        assert beginnings.cg_point_cost == 0

    def test_beginnings_allowed_species_m2m(self):
        """Test Beginnings can have M2M to Species."""
        beginnings = BeginningsFactory(starting_area=self.area)
        beginnings.allowed_species.add(self.species)
        assert self.species in beginnings.allowed_species.all()

    def test_beginnings_grants_species_languages_flag(self):
        """Test grants_species_languages flag for Misbegotten types."""
        beginnings = BeginningsFactory(
            starting_area=self.area,
            grants_species_languages=False,
        )
        assert beginnings.grants_species_languages is False

    def test_str_representation(self):
        """Test __str__ returns name and area."""
        beginnings = BeginningsFactory(
            name="Noble Birth",
            starting_area=self.area,
        )
        assert str(beginnings) == "Noble Birth (Test Area)"


class BeginningsGetStartingLanguagesTests(TestCase):
    """Beginnings.get_starting_languages ancestor walk (#3162).

    A child species' starting languages must union with EVERY ancestor's
    starting languages when grants_species_languages is set, via
    Species.lineage - not just the immediately selected species' own M2M.
    """

    @classmethod
    def setUpTestData(cls):
        cls.area = StartingAreaFactory(name="Ancestor Walk Area")
        cls.parent_species = SpeciesFactory(name="Khati")
        cls.child_species = SubspeciesFactory(name="Cani", parent=cls.parent_species)
        cls.parent_language = LanguageFactory(name="Khati Tongue")
        cls.child_language = LanguageFactory(name="Cani Yips")
        cls.parent_species.starting_languages.add(cls.parent_language)
        cls.child_species.starting_languages.add(cls.child_language)

    def test_child_species_inherits_parent_tongue_plus_own_rows(self):
        """A child species gets its own languages AND its ancestor's."""
        beginnings = BeginningsFactory(starting_area=self.area, grants_species_languages=True)
        languages = set(beginnings.get_starting_languages(self.child_species))
        assert languages == {self.parent_language, self.child_language}

    def test_grants_species_languages_false_skips_all_including_inherited(self):
        """grants_species_languages=False (Misbegotten) skips every species row,
        inherited or not - not just the child's own."""
        beginnings = BeginningsFactory(starting_area=self.area, grants_species_languages=False)
        languages = set(beginnings.get_starting_languages(self.child_species))
        assert languages == set()

    def test_species_with_no_parent_unchanged(self):
        """A parentless species' behavior is unchanged: just its own rows."""
        beginnings = BeginningsFactory(starting_area=self.area, grants_species_languages=True)
        languages = set(beginnings.get_starting_languages(self.parent_species))
        assert languages == {self.parent_language}

    def test_beginnings_own_starting_languages_always_included(self):
        """Beginnings.starting_languages rides along regardless of the species flag."""
        beginnings = BeginningsFactory(starting_area=self.area, grants_species_languages=False)
        own_language = LanguageFactory(name="Universal Argot")
        beginnings.starting_languages.add(own_language)
        languages = set(beginnings.get_starting_languages(self.child_species))
        assert languages == {own_language}


class BeginningsPreludeMissionTests(TestCase):
    """Beginnings.prelude_mission FK (#2470)."""

    def test_prelude_mission_defaults_to_null(self) -> None:
        beginnings = BeginningsFactory()
        assert beginnings.prelude_mission is None

    def test_prelude_mission_can_be_set(self) -> None:
        from world.missions.factories import MissionTemplateFactory

        template = MissionTemplateFactory(name="Prelude FK Test Template")
        beginnings = BeginningsFactory(prelude_mission=template)
        beginnings.refresh_from_db()
        assert beginnings.prelude_mission_id == template.id

    def test_template_delete_sets_prelude_mission_null(self) -> None:
        from world.character_creation.models import Beginnings
        from world.missions.factories import MissionTemplateFactory

        template = MissionTemplateFactory(name="Prelude FK Delete Test Template")
        beginnings = BeginningsFactory(prelude_mission=template)
        template.delete()
        # The Collector-driven SET_NULL bypasses per-instance .save(), so the
        # idmapper identity map needs an explicit flush before re-reading
        # (see sharedmemory-model skill's "Known stale-cache traps").
        Beginnings.flush_instance_cache()
        beginnings.refresh_from_db()
        assert beginnings.prelude_mission is None


class CharacterDraftBeginningsTests(TestCase):
    """Test CharacterDraft with Beginnings integration."""

    @classmethod
    def setUpTestData(cls):
        cls.account = AccountFactory()
        cls.area = StartingAreaFactory()

    def test_draft_selected_beginnings_fk(self):
        """Test CharacterDraft can reference Beginnings."""
        beginnings = BeginningsFactory(starting_area=self.area)
        draft = CharacterDraft.objects.create(
            account=self.account,
            selected_area=self.area,
            selected_beginnings=beginnings,
        )
        assert draft.selected_beginnings == beginnings

    def test_draft_beginnings_nullable(self):
        """Test selected_beginnings can be null."""
        draft = CharacterDraft.objects.create(
            account=self.account,
            selected_area=self.area,
        )
        assert draft.selected_beginnings is None


class PathStageCompletionTest(TestCase):
    """Test Path stage completion logic.

    Skill point allocation moved out of this stage into Attributes & Skills
    (#2426) — Stage 5 now reflects path selection only.
    """

    @classmethod
    def setUpTestData(cls):
        cls.account = AccountFactory()
        cls.path = PathFactory(
            name="Path of Steel",
            stage=PathStage.PROSPECT,
            minimum_level=1,
        )
        cls.tradition = TraditionFactory()

    def test_path_incomplete_without_path(self):
        """Stage 5 (Path) is incomplete without path selection."""
        draft = CharacterDraftFactory(account=self.account, selected_path=None)
        completion = draft.get_stage_completion()
        self.assertFalse(completion[CharacterDraft.Stage.PATH])

    def test_path_complete_with_path_selected(self):
        """Stage 5 (Path) is complete once a path is selected — skills don't gate it."""
        draft = CharacterDraftFactory(
            account=self.account,
            selected_path=self.path,
            selected_tradition=self.tradition,
            draft_data={"skills": {}, "specializations": {}},
        )
        completion = draft.get_stage_completion()
        self.assertTrue(completion[CharacterDraft.Stage.PATH])


class DistinctionStatBonusTests(TestCase):
    """Test distinction stat bonuses affect budget, not individual stat caps."""

    @classmethod
    def setUpTestData(cls):
        cls.stat_category = ModifierCategoryFactory(name="stat")
        cls.strength_type = ModifierTargetFactory(name="strength", category=cls.stat_category)
        cls.agility_type = ModifierTargetFactory(name="agility", category=cls.stat_category)

    def _add_distinction_to_draft(self, draft: CharacterDraft, distinction: object) -> None:
        """Add a distinction to draft's JSON data."""
        distinctions = draft.draft_data.get("distinctions", [])
        distinctions.append(
            {
                "distinction_id": distinction.id,
                "distinction_name": distinction.name,
                "distinction_slug": distinction.slug,
                "category_slug": distinction.category.slug,
                "rank": 1,
                "cost": distinction.cost_per_rank,
                "notes": "",
            }
        )
        draft.draft_data["distinctions"] = distinctions
        draft.save(update_fields=["draft_data"])

    def test_get_stat_bonuses_from_distinctions_empty(self):
        """No distinctions means no bonuses."""
        draft = CharacterDraftFactory()
        bonuses = draft.get_stat_bonuses_from_distinctions()
        assert bonuses == {}

    def test_get_stat_bonuses_from_distinctions_with_effect(self):
        """Distinction with stat effect returns its bonus in stored units."""
        distinction = DistinctionFactory()
        DistinctionEffectFactory(
            distinction=distinction,
            target=self.strength_type,
            value_per_rank=10,
            description="",
        )
        draft = CharacterDraftFactory()
        self._add_distinction_to_draft(draft, distinction)
        bonuses = draft.get_stat_bonuses_from_distinctions()
        assert bonuses == {"strength": 10}

    def test_get_all_stat_bonuses_combines_heritage_and_distinctions(self):
        """All bonuses aggregated from both species and distinctions."""
        distinction = DistinctionFactory()
        DistinctionEffectFactory(
            distinction=distinction,
            target=self.strength_type,
            value_per_rank=10,
            description="",
        )
        draft = CharacterDraftFactory()
        self._add_distinction_to_draft(draft, distinction)
        bonuses = draft.get_all_stat_bonuses()
        assert bonuses["strength"] == 10

    def test_budget_increases_with_positive_distinction_bonus(self):
        """Budget = 240 + 10 = 250 with a +10 distinction bonus."""
        distinction = DistinctionFactory()
        DistinctionEffectFactory(
            distinction=distinction,
            target=self.strength_type,
            value_per_rank=10,
            description="",
        )
        draft = CharacterDraftFactory()
        self._add_distinction_to_draft(draft, distinction)
        base = STAT_CREATION_BUDGET
        assert draft.calculate_stat_budget() == base + 10

    def test_budget_decreases_with_negative_distinction_bonus(self):
        """Budget = 240 - 10 = 230 with a -10 distinction penalty."""
        distinction = DistinctionFactory()
        DistinctionEffectFactory(
            distinction=distinction,
            target=self.strength_type,
            value_per_rank=-10,
            description="",
        )
        draft = CharacterDraftFactory()
        self._add_distinction_to_draft(draft, distinction)
        base = STAT_CREATION_BUDGET
        assert draft.calculate_stat_budget() == base - 10

    def test_penalty_under_a_whole_point_takes_nothing(self):
        """A -7 is less than one stat point, so it takes none; -15 takes one (#5369)."""
        small = DistinctionFactory()
        DistinctionEffectFactory(
            distinction=small,
            target=self.strength_type,
            value_per_rank=-7,
            description="",
        )
        large = DistinctionFactory()
        DistinctionEffectFactory(
            distinction=large,
            target=self.agility_type,
            value_per_rank=-15,
            description="",
        )
        draft = CharacterDraftFactory()
        self._add_distinction_to_draft(draft, small)
        self._add_distinction_to_draft(draft, large)
        assert draft.get_stat_bonuses_from_distinctions() == {"strength": 0, "agility": -10}
        assert draft.calculate_stat_budget() == STAT_CREATION_BUDGET - 10

    def test_stacking_bonuses_increase_budget(self):
        """Multiple distinction bonuses stack and increase budget."""
        d1 = DistinctionFactory()
        DistinctionEffectFactory(
            distinction=d1,
            target=self.strength_type,
            value_per_rank=10,
            description="",
        )
        d2 = DistinctionFactory()
        DistinctionEffectFactory(
            distinction=d2,
            target=self.agility_type,
            value_per_rank=10,
            description="",
        )
        draft = CharacterDraftFactory()
        self._add_distinction_to_draft(draft, d1)
        self._add_distinction_to_draft(draft, d2)
        base = STAT_CREATION_BUDGET
        assert draft.calculate_stat_budget() == base + 20


class CGPointsCalculationTests(TestCase):
    """Tests for CG points computation from actual data sources."""

    def test_no_beginnings_no_distinctions_returns_zero(self):
        """Spent is 0 when draft has no beginnings or distinctions."""
        draft = CharacterDraftFactory(selected_beginnings=None)
        assert draft.calculate_cg_points_spent() == 0

    def test_beginnings_cost_included(self):
        """Beginnings cg_point_cost is counted as spent."""
        beginnings = BeginningsFactory(cg_point_cost=15)
        draft = CharacterDraftFactory(selected_beginnings=beginnings)
        assert draft.calculate_cg_points_spent() == 15

    def test_distinction_costs_included(self):
        """Distinction costs from draft_data are summed."""
        draft = CharacterDraftFactory(selected_beginnings=None)
        draft.draft_data["distinctions"] = [
            {"distinction_id": 1, "cost": 5},
            {"distinction_id": 2, "cost": -3},
        ]
        draft.save(update_fields=["draft_data"])
        assert draft.calculate_cg_points_spent() == 2

    def test_beginnings_plus_distinctions(self):
        """Both beginnings and distinction costs are summed."""
        beginnings = BeginningsFactory(cg_point_cost=20)
        draft = CharacterDraftFactory(selected_beginnings=beginnings)
        draft.draft_data["distinctions"] = [
            {"distinction_id": 1, "cost": 10},
        ]
        draft.save(update_fields=["draft_data"])
        assert draft.calculate_cg_points_spent() == 30

    def test_starting_under_twenty_one_costs_one_point(self):
        """A starting age below 21 buys youth with one CG point (#3635)."""
        draft = CharacterDraftFactory(selected_beginnings=None, age=18)
        assert draft.calculate_cg_points_spent() == 1
        entry = draft.calculate_cg_points_breakdown()[0]
        assert entry["category"] == "age"
        assert entry["cost"] == 1

    def test_starting_at_twenty_one_or_older_costs_nothing(self):
        """The under-21 cost lifts at 21 exactly (#3635)."""
        for age in (21, 40):
            draft = CharacterDraftFactory(selected_beginnings=None, age=age)
            assert draft.calculate_cg_points_spent() == 0

    def test_remaining_accounts_for_spent(self):
        """Remaining = budget - spent."""
        from world.character_creation.models import CGPointBudget

        beginnings = BeginningsFactory(cg_point_cost=25)
        draft = CharacterDraftFactory(selected_beginnings=beginnings)
        budget = CGPointBudget.get_active_budget()
        assert draft.calculate_cg_points_remaining() == budget - 25


class CharacterDraftGMFieldsTest(TestCase):
    def test_defaults(self) -> None:
        from world.character_creation.factories import CharacterDraftFactory

        draft = CharacterDraftFactory()
        assert draft.is_gm_creation is False
        assert draft.target_table is None
        assert draft.story_title == ""
        assert draft.story_description == ""

    def test_gm_fields_can_be_set(self) -> None:
        from world.character_creation.factories import CharacterDraftFactory
        from world.gm.factories import GMTableFactory

        table = GMTableFactory()
        draft = CharacterDraftFactory(
            is_gm_creation=True,
            target_table=table,
            story_title="The Blade's Edge",
            story_description="A tale of...",
        )
        assert draft.is_gm_creation is True
        assert draft.target_table == table
        assert draft.story_title == "The Blade's Edge"
        assert draft.story_description == "A tale of..."


class OriginTemplateCleanTest(TestCase):
    def test_clean_does_not_refuse_a_name_path_over_its_saved_family_templates(self):
        """The rule moved to the form, because here it read the wrong state (#3673).

        ``clean()`` can only see ``self.family_templates`` as the database has
        it, and a ModelForm calls ``full_clean()`` before ``save_m2m()`` - so
        this check rejected every save that turned the name path on, including
        the ones that were selecting a Family Template in the same POST.
        ``UpbringingForm.clean()`` asks the submitted value instead; the Builder
        rail flags a saved route that still has none.
        """
        from world.character_creation.factories import OriginTemplateFactory

        template = OriginTemplateFactory(allows_name_family=True, family_templates=[])
        template.family_templates.clear()
        template.clean()
