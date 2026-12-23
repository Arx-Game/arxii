"""Tests for the CLEANUP area quality system (#1889)."""

from django.test import TestCase, override_settings

from world.areas.cleanup_services import (
    erode_area_quality,
    start_cleanup_project,
)
from world.areas.combat_erosion import erode_on_encounter_completed
from world.areas.constants import (
    AreaLevel,
)
from world.areas.factories import AreaFactory
from world.areas.models import AreaQuality
from world.character_sheets.factories import CharacterSheetFactory
from world.projects.constants import ProjectKind
from world.projects.services import donate_to_project
from world.scenes.factories import PersonaFactory
from world.traits.factories import CheckOutcomeFactory


def _ensure_check_outcomes():
    """Create the canonical CheckOutcome rows that start_cleanup_project looks up by name."""
    names_and_levels = [
        ("Failure", -1),
        ("Partial Success", 0),
        ("Success", 1),
        ("Critical Success", 2),
    ]
    for name, level in names_and_levels:
        CheckOutcomeFactory(name=name, success_level=level)


class CleanupServiceTests(TestCase):
    """The one erosion rule no player can reach: an untended area has nothing to lose."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.area = AreaFactory(name="Cleanup Neighborhood", level=AreaLevel.NEIGHBORHOOD)

    def test_erode_area_quality_no_quality_row_is_noop(self):
        erode_area_quality(self.area)
        self.assertFalse(AreaQuality.objects.filter(area=self.area).exists())


class CombatErosionTests(TestCase):
    """Tests for area quality erosion from combat encounters (#1889)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.area = AreaFactory(name="Combat Neighborhood", level=AreaLevel.NEIGHBORHOOD)
        cls.aq = AreaQuality.objects.create(area=cls.area, quality=4)

    def test_open_encounter_erodes_quality(self):
        from world.combat.constants import EncounterType

        erode_on_encounter_completed(
            encounter_type=EncounterType.OPEN_ENCOUNTER,
            area=self.area,
        )
        self.aq.refresh_from_db()
        self.assertEqual(self.aq.quality, 3)

    def test_duel_does_not_erode_quality(self):
        from world.combat.constants import EncounterType

        erode_on_encounter_completed(
            encounter_type=EncounterType.DUEL,
            area=self.area,
        )
        self.aq.refresh_from_db()
        self.assertEqual(self.aq.quality, 4)

    def test_party_combat_does_not_erode_quality(self):
        from world.combat.constants import EncounterType

        erode_on_encounter_completed(
            encounter_type=EncounterType.PARTY_COMBAT,
            area=self.area,
        )
        self.aq.refresh_from_db()
        self.assertEqual(self.aq.quality, 4)

    def test_none_area_is_noop(self):
        from world.combat.constants import EncounterType

        erode_on_encounter_completed(
            encounter_type=EncounterType.OPEN_ENCOUNTER,
            area=None,
        )
        self.aq.refresh_from_db()
        self.assertEqual(self.aq.quality, 4)


class CleanupE2ETests(TestCase):
    """What a contributor is given besides cleaner streets."""

    @classmethod
    def setUpTestData(cls) -> None:
        _ensure_check_outcomes()
        cls.area = AreaFactory(name="E2E Neighborhood", level=AreaLevel.NEIGHBORHOOD)
        cls.sheet = CharacterSheetFactory()
        cls.persona = PersonaFactory(character_sheet=cls.sheet)

    @override_settings(SEED_SAMPLE_CONTENT=True)  # ensure_cleanup_content gates on #2698
    def test_contributor_gets_resonance(self):
        from world.areas.seeds import ensure_cleanup_content
        from world.magic.models.aura import CharacterResonance

        hope = ensure_cleanup_content()
        project = start_cleanup_project(area=self.area, owner_persona=self.persona)
        # Set the resonance FK so the contribution resonance award fires.
        project.resonance = hope
        project.save(update_fields=["resonance"])

        from world.currency.services import get_or_create_purse

        purse = get_or_create_purse(self.sheet)
        purse.balance = 10000
        purse.save(update_fields=["balance"])
        donate_to_project(project, donor_persona=self.persona, amount=500)

        cr = CharacterResonance.objects.filter(character_sheet=self.sheet, resonance=hope).first()
        self.assertIsNotNone(cr)
        self.assertGreater(cr.balance, 0)


class CleanupSeedTests(TestCase):
    """Tests for cleanup seed content (#1889)."""

    def test_ensure_cleanup_content_is_idempotent(self):
        from world.areas.seeds import ensure_cleanup_content
        from world.projects.models import ProjectKindResonanceAward

        ensure_cleanup_content()
        ensure_cleanup_content()
        award = ProjectKindResonanceAward.objects.filter(kind=ProjectKind.CLEANUP).first()
        self.assertIsNotNone(award)
        self.assertGreater(award.resonance_award_amount, 0)
