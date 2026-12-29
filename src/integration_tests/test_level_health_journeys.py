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
    CombatParticipantFactory,
    EncounterScalingConfigFactory,
    OpponentTierTemplateFactory,
    ThreatPoolFactory,
)
from world.combat.models import CombatEncounter, CombatOpponent
from world.fatigue.tests import setup_stat
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, seed_default_gm_level_caps
from world.traits.constants import PrimaryStat
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.models import LevelHealth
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

    def type_cells(self, level: int, **cells: int) -> None:
        """Save the table's one page with ``cells`` typed into ``level``'s row."""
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
                post[f"form-{index}-{column}"] = typed or held or ""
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
