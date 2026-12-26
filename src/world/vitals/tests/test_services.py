"""Tests for vitals survivability service layer."""

from django.test import TestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.models import ConditionInstance
from world.seeds.modifier_values import seed_check_level_baselines
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.services import (
    calculate_death_difficulty,
    calculate_knockout_difficulty,
    calculate_wound_difficulty,
    process_damage_consequences,
)


class SeededLadderTestCase(TestCase):
    """The ladder the difficulty levels read: level 1 is 18 points and a level is 8 wide."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_level_baselines()


class CalculateKnockoutDifficultyTest(SeededLadderTestCase):
    def test_at_ten_percent_harder(self) -> None:
        result = calculate_knockout_difficulty(health_pct=0.1, level=1)
        # 10 points below x 0.6 of a level's width (8) per point = 48 more
        assert result == 18 + 48


class CalculateDeathDifficultyTest(SeededLadderTestCase):
    def test_negative_health_harder(self) -> None:
        result = calculate_death_difficulty(health_pct=-0.2, level=1)
        # 20 points below x a whole level's width (8) per point = 160 more
        assert result == 26 + 160


class CalculateWoundDifficultyTest(SeededLadderTestCase):
    def test_higher_damage_harder(self) -> None:
        result = calculate_wound_difficulty(damage=80, max_health=100, level=1)
        # 30 points over x 0.4 of a level's width (8) per point = 96 more
        assert result == 18 + 96


class ProcessDamageConsequencesTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.character = CharacterFactory(db_key="survivor")
        cls.sheet = CharacterSheetFactory(character=cls.character)
        cls.vitals = CharacterVitalsFactory(
            character_sheet=cls.sheet,
            health=15,
            max_health=100,
        )

    def test_no_pool_seeded_skips_gracefully(self) -> None:
        """When no consequence pool is seeded, the tiers skip — no crash, no consequence.

        This is the graceful-degradation path: a fresh/unseeded DB must not crash
        combat. With no knockout/death/wound pool configured, no condition applies.
        """
        result = process_damage_consequences(
            character_sheet=self.character.sheet_data,
            damage_dealt=5,
            damage_type=None,
        )
        assert result.knocked_out is False
        assert result.dying is False

        assert not ConditionInstance.objects.filter(target=self.character).exists()

    def test_no_vitals_returns_default(self) -> None:
        """Character with no CharacterSheet gets a default result.

        Post-OBJECTDB_PARAM refactor takes CharacterSheet | None; None covers
        the "no sheet at all" branch (the function's first guard).
        """
        CharacterFactory(db_key="no_vitals")
        result = process_damage_consequences(
            character_sheet=None,
            damage_dealt=5,
            damage_type=None,
        )
        assert result.message == "No vitals found"


class MaybeDangerRoundOnBleedOutTest(TestCase):
    """Unit tests for _maybe_danger_round_on_bleed_out helper."""

    def setUp(self) -> None:
        from evennia_extensions.factories import ObjectDBFactory

        self.room = ObjectDBFactory(db_typeclass_path="typeclasses.rooms.Room")

    def _char_in_room(self):
        from world.character_sheets.factories import CharacterSheetFactory

        sheet = CharacterSheetFactory()
        sheet.character.db_location = self.room
        sheet.character.save(update_fields=["db_location"])
        return sheet

    def test_non_combat_character_creates_danger_round(self) -> None:
        """A character outside combat causes a DANGER SceneRound to be created."""
        from world.scenes.models import SceneRound
        from world.vitals.services import _maybe_danger_round_on_bleed_out

        sheet = self._char_in_room()
        _maybe_danger_round_on_bleed_out(sheet)
        assert SceneRound.objects.filter(room_id=self.room.pk).exists()

    def test_in_combat_character_skips_danger_round(self) -> None:
        """A character already in active combat does NOT create a SceneRound."""
        from world.combat.constants import ParticipantStatus
        from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
        from world.scenes.constants import RoundStatus
        from world.scenes.models import SceneRound
        from world.vitals.services import _maybe_danger_round_on_bleed_out

        sheet = self._char_in_room()
        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING)
        CombatParticipantFactory(
            encounter=encounter,
            character_sheet=sheet,
            status=ParticipantStatus.ACTIVE,
        )
        _maybe_danger_round_on_bleed_out(sheet)
        assert not SceneRound.objects.filter(room_id=self.room.pk).exists()
