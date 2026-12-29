"""Journeys for the health staff type by hand for each level (#6078).

Expected numbers come from the issue: a typed cell is the health of that tier or character at
exactly that level, a character's stamina is added to hers, and a blank cell changes nothing.
"""

from __future__ import annotations

from decimal import Decimal

from django.urls import reverse

from integration_tests.harness import JourneyCase
from world.classes.factories import CharacterClassLevelFactory, ClassStageHealthRateFactory
from world.classes.models import PathStage
from world.combat.constants import OpponentTier, ParticipantStatus
from world.combat.factories import (
    BreakBarConfigFactory,
    CombatEncounterFactory,
    CombatParticipantFactory,
    CreaturePhaseTemplateFactory,
    EncounterScalingConfigFactory,
    OpponentTierTemplateFactory,
    ThreatPoolFactory,
)
from world.combat.models import CombatEncounter, CombatOpponent
from world.combat.scaling import compute_opponent_stat_block
from world.combat.services import spawn_from_creature_template
from world.covenants.constants import MentorBondAdjusted
from world.covenants.factories import (
    CovenantFactory,
    MentorBondFactory,
    seed_mentor_bond_defaults,
)
from world.fatigue.tests import setup_stat
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, seed_default_gm_level_caps
from world.traits.constants import PrimaryStat
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.models import CharacterVitals, LevelHealth
from world.vitals.services import get_vitals_consequence_config

UNTYPED_MOOK_HEALTH = 30
# 5% more for each level of the party's average, 10.
UNTYPED_MOOK_HEALTH_AGAINST_LEVEL_10 = 45
STAMINA = 10
STAMINA_WEIGHT = 2
RATE = 9


class StaffTypeHealthForALevel(JourneyCase):
    """Staff fill two cells of the table; a GM adds enemies and Ysmay's maximum follows."""

    def setUp(self) -> None:
        super().setUp()
        self.sign_in_staff()
        # The migration's blank rows: a test database is built without running migrations.
        LevelHealth.objects.bulk_create(LevelHealth(level=level) for level in range(1, 31))
        self.table = reverse("admin:arxii_levelhealth_changelist")

    def type_cells(self, level: int, **cells: int | str) -> None:
        """Save the table's one page with ``cells`` typed into ``level``'s row, "" to blank one."""
        rows = list(LevelHealth.objects.order_by("level"))
        post = {
            "form-TOTAL_FORMS": len(rows),
            "form-INITIAL_FORMS": len(rows),
            "_save": "Save",
        }
        for index, row in enumerate(rows):
            post[f"form-{index}-id"] = row.pk
            for column in ("character", "mook", "elite", "boss"):
                held = getattr(row, column)
                typed = cells.get(column) if row.level == level else None
                post[f"form-{index}-{column}"] = (held or "") if typed is None else typed
        response = self.client.post(self.table, post)
        self.assertEqual(response.status_code, 302, response.content)

    def test_every_level_can_be_typed_on_one_page(self) -> None:
        page = self.client.get(self.table)

        for column in ("character", "mook", "elite", "boss"):
            self.assertContains(page, f'name="form-29-{column}"')

    def test_an_enemy_has_the_health_typed_for_its_own_level(self) -> None:
        seed_default_gm_level_caps()
        room = self.make_room("The Test Room")
        ravenna = self.make_player("Ravenna", room=room)
        ysmay = self.make_player("Ysmay", room=room)
        GMProfileFactory(account=self.account_of(ravenna), level=GMLevel.JUNIOR)
        self.telnet(ysmay, "scene start")
        self.telnet(ysmay, "scene gm Ravenna")
        OpponentTierTemplateFactory(tier=OpponentTier.MOOK, base_health=UNTYPED_MOOK_HEALTH)
        pool = ThreatPoolFactory(name="Brawlers")
        self.telnet(ravenna, "encounter create timed")
        encounter = CombatEncounter.objects.get()
        EncounterScalingConfigFactory(per_avg_level_pct=Decimal("0.05"))
        fighter = CombatParticipantFactory(encounter=encounter, status=ParticipantStatus.ACTIVE)
        CharacterClassLevelFactory(character=fighter.character_sheet, level=10, is_primary=True)
        self.type_cells(5, mook=200)

        for name, level in (("Brute", 5), ("Lout", 4)):
            self.telnet(ravenna, f"encounter add tier=mook pool={pool.pk} level={level} {name}")

        self.assertEqual(
            dict(CombatOpponent.objects.values_list("name", "max_health")),
            {"Brute": 200, "Lout": UNTYPED_MOOK_HEALTH_AGAINST_LEVEL_10},
        )

        # The preview shows the enemy a blank level adds: the scene's level, 1 with none set.
        preview = self.telnet(ravenna, "encounter default mook")
        self.assertIn(f"Max health: {UNTYPED_MOOK_HEALTH_AGAINST_LEVEL_10}", preview)
        self.type_cells(1, mook=80)
        self.assertIn("Max health: 80", self.telnet(ravenna, "encounter default mook"))
        self.telnet(ravenna, f"encounter add tier=mook pool={pool.pk} Runt")
        self.assertEqual(CombatOpponent.objects.get(name="Runt").max_health, 80)

    def test_a_character_has_the_health_typed_for_her_level_and_her_stamina(self) -> None:
        config = get_vitals_consequence_config()
        config.stamina_to_health_weight = STAMINA_WEIGHT
        config.save(update_fields=["stamina_to_health_weight"])
        ysmay = self.make_player("Ysmay", room=self.make_room("Her Room"))
        sheet = ysmay.sheet_data
        held = CharacterClassLevelFactory(character=sheet, level=2, is_primary=True)
        ClassStageHealthRateFactory(
            character_class=held.character_class, stage=PathStage.PROSPECT, health_per_level=RATE
        )
        setup_stat(ysmay, PrimaryStat.STAMINA, STAMINA)
        vitals = CharacterVitalsFactory(character_sheet=sheet, base_max_health=None)

        self.type_cells(3, character=999)
        self.type_cells(1, character=999)
        self.type_cells(2, mook=999)
        self.type_cells(2, character=100)

        vitals.refresh_from_db()
        self.assertEqual(vitals.max_health, 100 + STAMINA * STAMINA_WEIGHT)

        # Blank again, her maximum is what her two class levels and her stamina give.
        self.type_cells(2, character="")

        vitals.refresh_from_db()
        self.assertEqual(vitals.max_health, 2 * RATE + STAMINA * STAMINA_WEIGHT)

    def level_two_character(self, name: str, health: int) -> CharacterVitals:
        """A character of level 2 with a maximum of 50 and ``health`` left of it."""
        sheet = self.make_player(name, room=self.room).sheet_data
        CharacterClassLevelFactory(character=sheet, level=2, is_primary=True)
        return CharacterVitalsFactory(
            character_sheet=sheet, base_max_health=None, max_health=50, health=health
        )

    def test_an_unhurt_character_stays_unhurt_when_her_level_gets_more_health(self) -> None:
        self.room = self.make_room("Her Room")
        unhurt = self.level_two_character("Ysmay", 50)
        hurt = self.level_two_character("Maren", 20)

        self.type_cells(2, character=300)

        for vitals in (unhurt, hurt):
            vitals.refresh_from_db()
        self.assertEqual((unhurt.health, unhurt.max_health), (300, 300))
        self.assertEqual((hurt.health, hurt.max_health), (20, 300))

    def test_a_mentored_character_has_the_health_of_the_level_her_bond_gives_her(self) -> None:
        """A level 5 mentor lifts a level 1 sidekick to one level below her own, 4 (#1696)."""
        self.room = self.make_room("Her Room")
        seed_mentor_bond_defaults()
        sidekick = self.make_player("Maren", room=self.room).sheet_data
        mentor = self.make_player("Ysmay", room=self.room).sheet_data
        for sheet, level in ((sidekick, 1), (mentor, 5)):
            CharacterClassLevelFactory(character=sheet, level=level, is_primary=True)
        MentorBondFactory(
            covenant=CovenantFactory(level=4),
            mentor_sheet=mentor,
            sidekick_sheet=sidekick,
            adjusted_party=MentorBondAdjusted.SIDEKICK,
            dissolved_at=None,
        )
        vitals = CharacterVitalsFactory(character_sheet=sidekick, base_max_health=None)

        self.type_cells(1, character=100)
        self.type_cells(4, character=400)

        vitals.refresh_from_db()
        self.assertEqual(vitals.max_health, 400)

    def test_every_enemy_column_sets_its_own_tier_and_a_blank_cell_changes_nothing(self) -> None:
        """Four level 5 characters: a typed cell is not grown by their level, a blank one is."""
        EncounterScalingConfigFactory(per_avg_level_pct=Decimal("0.05"))
        for tier in (OpponentTier.MOOK, OpponentTier.ELITE, OpponentTier.BOSS):
            OpponentTierTemplateFactory(tier=tier, base_health=100)
        encounter = CombatEncounterFactory()
        self.type_cells(5, mook=200, elite=500, boss=900)
        # 100 and 5% more for each of the party's five levels.
        for tier, typed in (("mook", 200), ("elite", 500), ("boss", 900)):
            for level, health in ((5, typed), (4, 125), (6, 125)):
                with self.subTest(tier=tier, level=level):
                    block = compute_opponent_stat_block(
                        tier, encounter, party_size=4, avg_level=5, opponent_level=level
                    )
                    self.assertEqual(block.max_health, health)

    def test_a_bosss_break_bar_keeps_its_share_of_a_typed_health(self) -> None:
        """A bar of 40 on a level 10 boss is 40 whatever the party's level, as her health is."""
        EncounterScalingConfigFactory(per_avg_level_pct=Decimal("0.05"))
        OpponentTierTemplateFactory(tier=OpponentTier.BOSS, base_health=100)
        phase = CreaturePhaseTemplateFactory(creature_template__threat_pool=ThreatPoolFactory())
        BreakBarConfigFactory(boss_phase=phase, max_threshold=40)
        self.type_cells(10, boss=900)

        for level, health, bar in ((10, 900, 40), (11, 200, 80)):
            with self.subTest(level=level):
                encounter = CombatEncounterFactory()
                fighter = CombatParticipantFactory(
                    encounter=encounter, status=ParticipantStatus.ACTIVE
                )
                CharacterClassLevelFactory(
                    character=fighter.character_sheet, level=20, is_primary=True
                )
                boss = spawn_from_creature_template(encounter, phase.creature_template, level=level)
                self.assertEqual((boss.max_health, boss.break_bar_threshold), (health, bar))

    def test_a_row_cannot_be_deleted_or_moved_to_another_level(self) -> None:
        row = LevelHealth.objects.get(level=2)
        delete = self.client.get(reverse("admin:arxii_levelhealth_delete", args=[row.pk]))
        page = self.client.get(reverse("admin:arxii_levelhealth_change", args=[row.pk]))

        self.assertEqual(delete.status_code, 403)
        self.assertNotContains(page, 'name="level"')
