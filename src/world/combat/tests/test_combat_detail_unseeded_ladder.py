"""A page read on a level ladder nobody has seeded answers with what it can (#5350)."""

from __future__ import annotations

from django.test import TestCase, tag
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from web.api.test_helpers import ApiClientMixin
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.modifier_models import ModifierLevelBaseline
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.conditions.constants import FoundationalCapability
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionInstanceFactory,
)
from world.roster.factories import RosterTenureFactory
from world.vitals.constants import DERIVED_STATUS_UNKNOWN

MISSING_ROW_LINE = "needs an authored row that is missing"


@tag("regression")
class ReadsOnAnUnseededLadderTests(ApiClientMixin, TestCase):
    """Regression for #5350.

    Awareness is a level on the check ladder. With the capability authored and the ladder
    not, the combat detail raised ``ModifierConfigError`` out of the serializer and answered
    500. A page is not an action: it logs the missing row once and says the status could not
    be worked out, while every other field is answered.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        # Awareness is authored, so reading it needs a level; the ladder it is read on is not.
        CapabilityTypeFactory(name=FoundationalCapability.AWARENESS, innate_level_tenths=10)
        cls.staff = AccountFactory(is_staff=True)
        cls.encounter = CombatEncounterFactory()
        for _ in range(2):
            CombatParticipantFactory(
                encounter=cls.encounter, character_sheet=CharacterSheetFactory()
            )
        CombatOpponentFactory(encounter=cls.encounter, name="Brute")
        cls.sheet_id = cls.encounter.participants.first().character_sheet_id
        ModifierLevelBaseline.objects.all().delete()

    def setUp(self) -> None:
        self.assertFalse(ModifierLevelBaseline.objects.exists())
        self.client = APIClient()
        self.client.force_authenticate(user=self.staff)

    def test_the_combat_detail_answers_200_logs_the_row_once_and_says_unknown(self) -> None:
        with self.assertLogs("world.checks.exceptions", level="ERROR") as logged:
            response = self.client.get(f"/api/combat/{self.encounter.pk}/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [row["character_status"] for row in response.data["participants"]],
            [DERIVED_STATUS_UNKNOWN] * 2,
        )
        self.assertEqual([opponent["name"] for opponent in response.data["opponents"]], ["Brute"])
        lines = [line for line in logged.output if MISSING_ROW_LINE in line]
        self.assertEqual(len(lines), 1, logged.output)

    def test_the_vitals_page_answers_200_and_says_unknown(self) -> None:
        with self.assertLogs("world.checks.exceptions", level="ERROR") as logged:
            response = self.client.get(f"/api/vitals/{self.sheet_id}/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], DERIVED_STATUS_UNKNOWN)
        self.assertEqual(sum(MISSING_ROW_LINE in line for line in logged.output), 1)

    def test_the_conditions_summary_answers_200_and_leaves_out_what_it_cannot_read(self) -> None:
        account = AccountFactory()
        sheet = CharacterSheetFactory()
        RosterTenureFactory(
            roster_entry__character_sheet__character=sheet.character,
            player_data__account=account,
        )
        instance = ConditionInstanceFactory(target=sheet.character)
        ConditionCapabilityEffectFactory(
            condition=instance.condition,
            capability=CapabilityTypeFactory(name="sight"),
            level_tenths=10,
        )

        with self.assertLogs("world.checks.exceptions", level="ERROR") as logged:
            response = self.api_as(sheet.character).get("/api/conditions/character/summary/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["capability_values"], {})
        self.assertEqual(response.data["total_conditions"], 1)
        self.assertEqual(sum(MISSING_ROW_LINE in line for line in logged.output), 1)
