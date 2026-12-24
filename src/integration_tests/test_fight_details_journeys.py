"""Journey for the details a player opens on a fight's line (#5700).

Two fights go on at the same time in two rooms. In each, a caster burns an oiled enemy, and
the fire sets off the same condition on it. Once the rounds are over, Hobb opens the details of
his own cast. They name the enemy of his fight and nobody from the other one, and they still do
in the next round. A player who is not in the fight reads no effects at all.
"""

from __future__ import annotations

from django.test import tag
from evennia.objects.models import ObjectDB

from actions.constants import ActionBackend
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from integration_tests.test_technique_effect_damage_journeys import _DamageField
from world.checks.test_helpers import force_every_check_outcome
from world.combat.constants import ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.models import CombatEncounter, CombatOpponent, CombatRoundAction
from world.combat.services import begin_declaration_phase, resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import ConditionDamageInteractionFactory, ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.conditions.services import apply_condition
from world.fatigue.constants import EffortLevel
from world.magic.factories import CharacterAnimaFactory, CharacterTechniqueFactory
from world.scenes.constants import RoundStatus
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals


@tag("regression")
class TheDetailsOfOneFightOfTwo(_DamageField):
    """Hobb burns a Bandit in the Yard while Ysmay burns a Cutpurse in the Cellar."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        self.lash = self.technique(self.ember, (1, self.fire))
        cellar = self.make_room("The Cellar")
        self.ysmay = self.make_player("Ysmay", room=cellar)
        self.maud = self.make_player("Maud", room=self.yard)
        sheet = self.ysmay.sheet_data
        CharacterVitals.objects.create(
            character_sheet=sheet, health=100, max_health=100, base_max_health=100
        )
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)
        CharacterTechniqueFactory(character=sheet, technique=self.lash)
        self.elsewhere = CombatEncounterFactory(
            status=RoundStatus.BETWEEN_ROUNDS, round_number=0, room=cellar
        )
        CombatParticipantFactory(
            encounter=self.elsewhere, character_sheet=sheet, status=ParticipantStatus.ACTIVE
        )
        self.cutpurse = CombatOpponentFactory(
            encounter=self.elsewhere, name="Cutpurse", health=200, max_health=200
        )
        self.encounter.status = RoundStatus.BETWEEN_ROUNDS
        self.encounter.save()

        oiled = ConditionTemplateFactory(name="Oiled")
        self.ablaze = ConditionTemplateFactory(name="Ablaze")
        ConditionDamageInteractionFactory(
            condition=oiled,
            damage_type=self.fire,
            removes_condition=True,
            applies_condition=self.ablaze,
        )
        for enemy in (self.bandit, self.cutpurse):
            apply_condition(enemy.objectdb, oiled)

    def burn(self, caster: ObjectDB, fight: CombatEncounter, enemy: CombatOpponent) -> int:
        """The cast as the web client sends it, and the round played; the cast's line."""
        round_number = CombatEncounter.objects.get(pk=fight.pk).round_number
        ref = ActionRef(
            backend=ActionBackend.COMBAT, technique_id=self.lash.pk, action_slot="focused"
        )
        declared = dispatch_player_action(
            caster,
            ref,
            {"effort_level": EffortLevel.MEDIUM, "focused_opponent_target_id": enemy.pk},
        )
        self.assertTrue(declared.deferred, declared)
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")):
            resolve_round(fight)
        action = CombatRoundAction.objects.get(
            participant__encounter=fight, round_number=round_number
        )
        self.assertIsNotNone(action.interaction_id)
        return action.interaction_id

    def effects(self, reader: ObjectDB, line: int) -> list[str]:
        response = self.api(self.account_of(reader)).get(
            "/api/combat/action-outcome-details/", {"action_interaction_ids": str(line)}
        )
        self.assertEqual(response.status_code, 200, response.data)
        return [row["label"] for row in response.data[0]["effects"]]

    def test_the_details_name_only_this_fights_enemy(self) -> None:
        """Regression for #5700. Both enemies caught fire while Hobb's round was open."""
        begin_declaration_phase(self.encounter)
        begin_declaration_phase(self.elsewhere)
        elsewhere_line = self.burn(self.ysmay, self.elsewhere, self.cutpurse)
        line = self.burn(self.hobb, self.encounter, self.bandit)
        self.assertCountEqual(
            ConditionInstance.objects.filter(
                condition=self.ablaze, source_description="Triggered by Fire damage"
            ).values_list("target_id", flat=True),
            [self.bandit.objectdb_id, self.cutpurse.objectdb_id],
        )
        fight = CombatEncounter.objects.get(pk=self.encounter.pk)
        self.assertEqual(fight.status, RoundStatus.BETWEEN_ROUNDS)

        self.assertEqual(self.effects(self.hobb, line), ["Synergy: Ablaze on Bandit"])
        self.assertEqual(self.effects(self.ysmay, elsewhere_line), ["Synergy: Ablaze on Cutpurse"])
        for stranger in (self.ysmay, self.maud):
            self.assertEqual(self.effects(stranger, line), [])

    def test_the_details_stay_with_their_own_round(self) -> None:
        """Regression for #5700. The Bandit caught fire in round one and not in round two."""
        begin_declaration_phase(self.encounter)
        first = self.burn(self.hobb, self.encounter, self.bandit)
        begin_declaration_phase(self.encounter)
        self.assertEqual(self.effects(self.hobb, first), ["Synergy: Ablaze on Bandit"])

        second = self.burn(self.hobb, self.encounter, self.bandit)
        self.assertEqual(self.effects(self.hobb, first), ["Synergy: Ablaze on Bandit"])
        self.assertEqual(self.effects(self.hobb, second), [])
