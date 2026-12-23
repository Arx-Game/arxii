"""Journeys for conditions that reach the fight (#4572).

A condition a technique lays on someone in a fight does what its row says, whoever carries it.
Two player characters, Brenna and Cassian, stand against a hired brute. The brute's attack picks
whoever it hates most (highest threat), a bleed on the brute costs it health when the round ends,
and a quickening on Cassian moves him ahead of the faster-trained Brenna in the round's order.

Every expected number below is an authored value on a row built in ``setUp``, not something read
back from the code under test:

- Brenna is the one the brute has been fighting: her threat with it is 20. Her covenant role is
  quick (speed rank 3). Cassian has no threat with the brute and a slower role (speed rank 8).
- "Taunting Mark" (draws aggro, aggro priority 50) on Cassian lifts his threat to 0 + 50 = 50,
  past Brenna's 20, so the brute swings at him. Without it the brute swings at Brenna.
- "Quickened Step" (turn order modifier +6) takes Cassian from rank 8 to 8 - 6 = 2, ahead of
  Brenna's 3. The brute ranks 15 and acts last either way.
- The brute's swing is worth ``npc_blow_damage`` to its target (the brute's level in its damage
  range, less the target's toughness, #5424). The defence roll is fixed at a plain success, so
  the target of that swing loses exactly that much of 100 health.
- "Slow Bleed" (6 fire damage a round, no scaling) meets the brute's toughness like any hit
  (#5424). The 6 reads back as level 1, because it is under the middle of level 1's 10 to 15
  range. A mook brute's toughness is its own level 1, a gap of 0, which mitigates 40 percent
  (the seeded placeholder row). So 6 less 40 percent is 3.6, 4 rounded up, and the brute goes
  from 50 health to 46 when the round ends.
- "Sapped Arm" (20 percent less damage dealt, stacks to 3) on the brute takes 20 percent off its
  blow for each stack (#5647), so with three stacks Brenna loses 40 percent of the blow.
- "Mounting Strain" is counted in points (#5566). Its stages are "Worn" at 5 points and "Frayed"
  at 10, and each stage row also carries a round timer of 1. A stage with a severity threshold
  is entered when severity reaches it (the field's help text), so Brenna at 5 points is Worn
  and stays Worn while rounds pass, and at 10 points she is Frayed.
"""

from __future__ import annotations

from django.test import tag

from actions.constants import ActionBackend
from actions.factories import ActionTemplateFactory
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import make_check_result
from world.checks.types import CheckResult
from world.combat.constants import (
    ActionCategory,
    ParticipantStatus,
    TargetingMode,
    TargetSelection,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
    ThreatRecordFactory,
)
from world.combat.models import CombatOpponentAction, ThreatRecord
from world.combat.services import get_resolution_order, resolve_round
from world.combat.services.damage_level import npc_blow_damage
from world.combat.test_helpers import seed_damage_levels
from world.conditions.constants import DurationType
from world.conditions.factories import (
    ConditionDamageOverTimeFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.models import ConditionDamageDealtModifier
from world.conditions.services import (
    advance_condition_severity,
    apply_condition,
    set_stage_from_severity,
)
from world.covenants.factories import CovenantRoleFactory
from world.fatigue.constants import EffortLevel
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueFactory,
)
from world.scenes.constants import RoundStatus
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.vitals.models import CharacterVitals
from world.vitals.services import get_vitals_consequence_config

BRENNA_THREAT = 20
TAUNT_AGGRO = 50
BRUTE_HEALTH = 50
BLEED_DAMAGE = 6
BLEED_LOST = 4  # 6 less the 40 percent a gap of 0 mitigates, rounded half up
PC_HEALTH = 100
SAPPED_PERCENT = -20
STRAIN_WORN = 5
STRAIN_FRAYED = 10


def _plain_success(*args: object, **kwargs: object) -> CheckResult:
    """A defence roll fixed at success level 0, which takes the swing at full strength."""
    return make_check_result(0)


class ConditionsThatReachTheFight(JourneyCase):
    """Brenna and Cassian against a brute, with the conditions a technique would lay on them."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.yard = self.make_room("The Yard")
        self.brenna = self.make_player("Brenna", room=self.yard)
        self.cassian = self.make_player("Cassian", room=self.yard)
        for player in (self.brenna, self.cassian):
            CharacterVitals.objects.create(
                character_sheet=player.sheet_data,
                health=PC_HEALTH,
                max_health=PC_HEALTH,
                base_max_health=PC_HEALTH,
            )

        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.yard
        )
        self.brenna_seat = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.brenna.sheet_data,
            status=ParticipantStatus.ACTIVE,
            covenant_role=CovenantRoleFactory(speed_rank=3),
        )
        self.cassian_seat = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.cassian.sheet_data,
            status=ParticipantStatus.ACTIVE,
            covenant_role=CovenantRoleFactory(speed_rank=8),
        )

        pool = ThreatPoolFactory()
        self.swing = ThreatPoolEntryFactory(
            pool=pool,
            targeting_mode=TargetingMode.SINGLE,
            target_selection=TargetSelection.HIGHEST_THREAT,
        )
        self.brute = CombatOpponentFactory(
            encounter=self.encounter,
            threat_pool=pool,
            health=BRUTE_HEALTH,
            max_health=BRUTE_HEALTH,
        )
        ThreatRecordFactory(
            encounter=self.encounter,
            opponent=self.brute,
            participant=self.brenna_seat,
            threat_value=BRENNA_THREAT,
        )

        self.taunting_mark = ConditionTemplateFactory(
            name="Taunting Mark", draws_aggro=True, aggro_priority=TAUNT_AGGRO
        )
        self.quickened_step = ConditionTemplateFactory(name="Quickened Step", turn_order_modifier=6)
        self.slow_bleed = ConditionTemplateFactory(name="Slow Bleed")
        ConditionDamageOverTimeFactory(
            condition=self.slow_bleed,
            damage_type=DamageTypeFactory(name="Bleed Fire"),
            base_damage=BLEED_DAMAGE,
            scales_with_severity=False,
            scales_with_stacks=False,
        )

        self._give_brenna_a_technique()

    def _give_brenna_a_technique(self) -> None:
        """Brenna knows a technique that does no damage, so only the conditions move health."""
        check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check_type, trait=StatTraitFactory(), weight=1)
        self.technique = TechniqueFactory(
            gift=GiftFactory(),
            anima_cost=1,
            effect_type=EffectTypeFactory(base_power=10),
            damage_profile=False,
            action_category=ActionCategory.PHYSICAL,
            action_template=ActionTemplateFactory(check_type=check_type),
        )
        sheet = self.brenna.sheet_data
        CharacterTechniqueFactory(character=sheet, technique=self.technique)
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)

    def _brenna_declares(self) -> None:
        """Brenna declares her technique against the brute, the way the web client does."""
        ref = ActionRef(
            backend=ActionBackend.COMBAT,
            technique_id=self.technique.pk,
            action_slot="focused",
        )
        declared = dispatch_player_action(
            self.brenna,
            ref,
            {
                "effort_level": EffortLevel.MEDIUM,
                "focused_opponent_target_id": self.brute.pk,
            },
        )
        self.assertTrue(declared.deferred)

    def _round(self) -> None:
        resolve_round(self.encounter, defense_check_fn=_plain_success)

    def _blow(self, player) -> int:
        """What the brute's swing is worth to ``player``, before any defence."""
        return npc_blow_damage(self.brute, self.swing, player.sheet_data)

    def _health(self, player) -> int:
        return CharacterVitals.objects.get(character_sheet=player.sheet_data).health

    def _swing_targets(self) -> list:
        action = CombatOpponentAction.objects.get(opponent=self.brute, round_number=1)
        return list(action.targets.all())

    def _initiative(self) -> list[int]:
        """The initiative order a player sees: ``resolution_order`` on the encounter payload."""
        response = self.api(self.account_of(self.brenna)).get(f"/api/combat/{self.encounter.pk}/")
        self.assertEqual(response.status_code, 200)
        return response.json()["resolution_order"]

    # -- who the brute hits ---------------------------------------------------

    def test_the_brute_hits_the_one_it_has_been_fighting(self) -> None:
        self._brenna_declares()

        self._round()

        self.assertEqual(self._swing_targets(), [self.brenna_seat])
        self.assertEqual(self._health(self.brenna), PC_HEALTH - self._blow(self.brenna))
        self.assertEqual(self._health(self.cassian), PC_HEALTH)

    def test_a_taunting_mark_pulls_the_swing_onto_its_bearer(self) -> None:
        apply_condition(self.cassian, self.taunting_mark)
        self._brenna_declares()

        self._round()

        self.assertEqual(self._swing_targets(), [self.cassian_seat])
        self.assertEqual(self._health(self.cassian), PC_HEALTH - self._blow(self.cassian))
        self.assertEqual(self._health(self.brenna), PC_HEALTH)
        # The pull is read when the brute chooses; nothing is written to its grudge.
        self.assertEqual(
            list(
                ThreatRecord.objects.filter(opponent=self.brute).values_list(
                    "participant_id", "threat_value"
                )
            ),
            [(self.brenna_seat.pk, BRENNA_THREAT)],
        )

    # -- what happens to the brute --------------------------------------------

    def test_a_bleed_on_the_brute_costs_it_health_when_the_round_ends(self) -> None:
        apply_condition(self.brute.objectdb, self.slow_bleed)
        self._brenna_declares()

        self._round()

        self.brute.refresh_from_db()
        self.assertEqual(self.brute.health, BRUTE_HEALTH - BLEED_LOST)

    def test_a_brute_with_no_bleed_keeps_its_health(self) -> None:
        self._brenna_declares()

        self._round()

        self.brute.refresh_from_db()
        self.assertEqual(self.brute.health, BRUTE_HEALTH)

    @tag("regression")
    def test_each_stack_of_a_sapped_arm_takes_more_off_the_brutes_blow(self) -> None:
        """Regression for #5647. Three stacks took no more off the blow than one did."""
        # The brute's swing names no damage type, so it counts as Physical.
        config = get_vitals_consequence_config()
        config.physical_damage_type = DamageTypeFactory(name="Physical")
        config.save(update_fields=["physical_damage_type"])
        sapped = ConditionTemplateFactory(name="Sapped Arm", max_stacks=3)
        ConditionDamageDealtModifier.objects.create(
            condition=sapped,
            damage_type=config.physical_damage_type,
            modifier_percent=SAPPED_PERCENT,
        )
        blow = self._blow(self.brenna)
        for _ in range(3):
            apply_condition(self.brute.objectdb, sapped)
        self._brenna_declares()

        self._round()

        # Three times 20 percent off leaves 40 percent of the blow, rounded down.
        self.assertEqual(self._health(self.brenna), PC_HEALTH - blow * 40 // 100)

    # -- a condition counted in points keeps the stage its points have reached --

    def _strain_brenna(self):
        """Brenna gains Mounting Strain at 5 points, placed the way a points condition is."""
        strain = ConditionTemplateFactory(
            name="Mounting Strain", default_duration_type=DurationType.PERMANENT
        )
        ConditionStageFactory(
            condition=strain,
            stage_order=1,
            name="Worn",
            severity_threshold=STRAIN_WORN,
            rounds_to_next=1,
        )
        ConditionStageFactory(
            condition=strain,
            stage_order=2,
            name="Frayed",
            severity_threshold=STRAIN_FRAYED,
            rounds_to_next=1,
        )
        instance = apply_condition(self.brenna, strain, severity=STRAIN_WORN).instance
        set_stage_from_severity(instance)
        return instance

    def _strain_row(self) -> dict:
        """Mounting Strain as Brenna's own conditions list sends it to the web."""
        response = self.api(self.account_of(self.brenna)).get(
            "/api/conditions/character/", HTTP_X_CHARACTER_ID=str(self.brenna.pk)
        )
        self.assertEqual(response.status_code, 200)
        rows = [row for row in response.json() if row["name"] == "Mounting Strain"]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_a_strain_at_its_first_stage_shows_that_stage(self) -> None:
        self._strain_brenna()

        row = self._strain_row()

        self.assertEqual(row["stage_name"], "Worn")
        self.assertEqual(row["severity"], STRAIN_WORN)

    @tag("regression")
    def test_a_round_does_not_move_a_points_condition_to_its_next_stage(self) -> None:
        """Regression for #5566. Her points have reached Worn only, so a round leaves her Worn.

        Previously the round timer on the Worn row moved her to Frayed when the round ended,
        at 5 of the 10 points Frayed asks for.
        """
        self._strain_brenna()
        self._brenna_declares()

        self._round()

        row = self._strain_row()
        self.assertEqual(row["stage_name"], "Worn")
        self.assertEqual(row["severity"], STRAIN_WORN)

    def test_points_that_reach_the_next_stage_move_her_there(self) -> None:
        instance = self._strain_brenna()
        self._brenna_declares()
        self._round()

        advance_condition_severity(instance, STRAIN_FRAYED - STRAIN_WORN)

        row = self._strain_row()
        self.assertEqual(row["stage_name"], "Frayed")
        self.assertEqual(row["severity"], STRAIN_FRAYED)

    # -- who goes first -------------------------------------------------------

    def test_the_quicker_role_goes_first_without_a_quickening(self) -> None:
        self.assertEqual(self._initiative(), [self.brenna_seat.pk, self.cassian_seat.pk])
        self.assertEqual(
            get_resolution_order(self.encounter),
            [("pc", self.brenna_seat), ("pc", self.cassian_seat), ("npc", self.brute)],
        )

    def test_a_quickening_puts_its_bearer_ahead_of_the_quicker_role(self) -> None:
        apply_condition(self.cassian, self.quickened_step)

        self.assertEqual(self._initiative(), [self.cassian_seat.pk, self.brenna_seat.pk])
        self.assertEqual(
            get_resolution_order(self.encounter),
            [("pc", self.cassian_seat), ("pc", self.brenna_seat), ("npc", self.brute)],
        )

    # -- all of it in one round -----------------------------------------------

    def test_one_round_with_all_three_conditions(self) -> None:
        apply_condition(self.cassian, self.taunting_mark)
        apply_condition(self.cassian, self.quickened_step)
        apply_condition(self.brute.objectdb, self.slow_bleed)
        self.assertEqual(self._initiative(), [self.cassian_seat.pk, self.brenna_seat.pk])
        self._brenna_declares()

        self._round()

        self.assertEqual(self._swing_targets(), [self.cassian_seat])
        self.assertEqual(self._health(self.cassian), PC_HEALTH - self._blow(self.cassian))
        self.assertEqual(self._health(self.brenna), PC_HEALTH)
        self.brute.refresh_from_db()
        self.assertEqual(self.brute.health, BRUTE_HEALTH - BLEED_LOST)
