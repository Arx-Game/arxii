"""Journeys for slice 4 of #4759 (#4808): what a party does in a standoff carries into the
fight. A press that succeeds lays its approach's conditions; the party springing the fight
makes round one an ambush; and a vow perk that answers during a negotiation reaches the
standoff's own rolls. Each line is typed the way a player types it."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import patch

from django.test import tag

from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
from world.checks.services import _compute_check_breakdown, perform_check
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.combat.constants import CauseKind
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    CreatureTemplateFactory,
    seed_scaling_defaults,
)
from world.combat.models import CombatOpponent
from world.combat.round_context import CombatRoundContext
from world.combat.services import resolve_round
from world.conditions.constants import DurationType, StackBehavior
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionDamageOverTimeFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.models import ConditionInstance
from world.conditions.services import has_condition
from world.covenants.constants import CYNOSURE_VOW_SLUG
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
    SubroleCovenantRoleFactory,
    VowSituationalPerkFactory,
    VowSituationalPerkSituationFactory,
)
from world.covenants.perks import evaluators
from world.covenants.perks.constants import (
    PerkBeneficiary,
    PerkEffectKind,
    Situation,
    SituationOriginSide,
)
from world.covenants.perks.context import NO_PARAMS, SituationContext
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    TechniqueAppliedConditionFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
    ThreadFactory,
)
from world.magic.models.techniques import ConditionTargetKind
from world.mechanics.factories import PropertyFactory
from world.scenes.interaction_services import get_active_scene
from world.standoffs.constants import StandoffGroupState
from world.standoffs.factories import CreatureDriveFactory, StandoffApproachFactory
from world.standoffs.models import StandoffConfig
from world.standoffs.services.state import is_in_standoff, open_standoff
from world.standoffs.services.verbs import press_grade
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder

SPY = "world.standoffs.services.verbs.perform_check"
PERK_BONUS = 8  # magnitude_tenths 10 = 1.0 x one level's width (8) at the vow thread's rung


class StandoffJourneyBase(JourneyCase):
    """Ysmay faces a band of Roadside Toughs at the river gate, one tough standing."""

    them = "Roadside Toughs"

    def setUp(self) -> None:
        super().setUp()
        seed_scaling_defaults()
        self.gate = self.make_room("The River Gate")
        self.ysmay = self.make_player("Ysmay", room=self.gate)
        self.sheet = self.ysmay.sheet_data
        config = StandoffConfig.load()
        config.read_check_type = CheckTypeFactory()
        config.terms_check_type = CheckTypeFactory()
        config.save()
        self.read_check = config.read_check_type
        self.unnerved = ConditionTemplateFactory(name="Unnerved (journey)")
        self.steadied = ConditionTemplateFactory(name="Steadied (journey)")
        self.menace = StandoffApproachFactory(
            name="Bored Menace (journey)",
            target_condition=self.unnerved,
            ally_condition=self.steadied,
        )
        self.toughs = CreatureTemplateFactory(name="Roadside Toughs", cause=CauseKind.NONE)
        CreatureDriveFactory(
            creature_template=self.toughs, property=PropertyFactory(name="Greedy (journey)")
        )
        self.encounter = CombatEncounterFactory(room=self.gate)
        self.participant = CombatParticipantFactory(
            encounter=self.encounter, character_sheet=self.sheet
        )
        self.tough = self.stand_tough()
        open_standoff(self.encounter)
        self.success = CheckOutcomeFactory(name="Standoff success (journey)", success_level=1)

    def stand_tough(self) -> CombatOpponent:
        return CombatOpponentFactory(
            encounter=self.encounter, creature_template=self.toughs, name="a tough"
        )

    def press(self, outcome) -> str:
        with force_check_outcome(outcome):
            return self.telnet(
                self.ysmay, "standoff press Bored Menace (journey) on Roadside Toughs"
            )


class PressCarriesIntoTheAmbush(StandoffJourneyBase):
    def test_a_successful_press_unnerves_them_and_springing_it_is_an_ambush(self) -> None:
        told = self.press(self.success)
        self.assertIn("Success", told)
        self.assertTrue(has_condition(self.tough.objectdb, self.unnerved))
        self.assertTrue(has_condition(self.ysmay, self.steadied))

        told = self.telnet(self.ysmay, "standoff fight")
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.round_number, 1, told)
        self.assertTrue(self.encounter.initiated_by_pc_side)
        self.assertTrue(self.encounter.opened_from_parley)
        self.assertEqual(
            set(self.encounter.standoff_groups.values_list("state", flat=True)),
            {StandoffGroupState.FIGHTING},
        )
        # Round one: the tough is still unnerved, and the ambush perk's situation holds
        # for Ysmay's round-one resolution.
        self.assertTrue(has_condition(self.tough.objectdb, self.unnerved))
        ctx = SituationContext(
            holder=self.sheet,
            subject=self.sheet,
            target=None,
            resolution=CombatRoundContext(self.participant),
        )
        self.assertTrue(evaluators.ambush_underway(ctx, NO_PARAMS))
        self.assertTrue(evaluators.combat_opened_from_parley(ctx, NO_PARAMS))

    def test_a_failed_or_botched_press_lays_nothing(self) -> None:
        for level in (0, -1, -2):
            outcome = CheckOutcomeFactory(
                name=f"Standoff tier {level} (journey)", success_level=level
            )
            told = self.press(outcome)
            self.assertNotIn("Success.", told)
            self.assertFalse(has_condition(self.tough.objectdb, self.unnerved), level)
            self.assertFalse(has_condition(self.ysmay, self.steadied), level)


class EnemiesBreakTheStandoff(StandoffJourneyBase):
    @tag("regression")
    def test_enemies_attacking_first_ambush_the_party_in_round_one(self) -> None:
        """Regression for #5671. Toughs who guard their road lose patience and attack. That is
        an ambush by them (maintainer ruling 2026-12-23), so in round one a perk written for an
        enemy's ambush answers and one written for the party's own does not. Before, neither did.
        From round two on the ambush is over."""
        self.tough.cause = CauseKind.TERRITORY
        self.tough.save(update_fields=["cause"])
        config = StandoffConfig.load()
        config.territory_patience = 1
        config.save(update_fields=["territory_patience"])

        told = self.press(CheckOutcomeFactory(name="Standoff failure (journey)", success_level=-1))

        self.assertIn("They attack!", told)
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.round_number, 1, told)
        self.assertIs(self.encounter.initiated_by_pc_side, False)
        ctx = SituationContext(
            holder=self.sheet,
            subject=self.sheet,
            target=None,
            resolution=CombatRoundContext(self.participant),
        )
        theirs = replace(NO_PARAMS, origin_side=SituationOriginSide.THEIRS)
        ours = replace(NO_PARAMS, origin_side=SituationOriginSide.OURS)
        self.assertTrue(evaluators.ambush_underway(ctx, theirs))
        self.assertFalse(evaluators.ambush_underway(ctx, ours))

        self.encounter.round_number = 2
        self.encounter.save(update_fields=["round_number"])
        self.assertFalse(evaluators.ambush_underway(ctx, theirs))


class NegotiationPerkReachesTheRead(StandoffJourneyBase):
    """Ysmay's vow answers during a negotiation, and a standoff read is one."""

    def setUp(self) -> None:
        super().setUp()
        ensure_level_ladder()
        role = CovenantRoleFactory()
        CharacterCovenantRoleFactory(
            character_sheet=self.sheet, covenant=CovenantFactory(), covenant_role=role, engaged=True
        )
        perk = VowSituationalPerkFactory(
            covenant_role=role,
            beneficiary=PerkBeneficiary.SELF,
            effect_kind=PerkEffectKind.CHECK_BONUS,
            magnitude_tenths=10,
            check_type=None,
        )
        VowSituationalPerkSituationFactory(perk=perk, situation=Situation.DURING_NEGOTIATION)
        ThreadFactory(owner=self.sheet, level=100, as_covenant_role_thread=role)

    def _read_total(self) -> tuple[int, int]:
        """The read's rolled total, and the total the same roll has with no situation."""
        captured: list[tuple[int, dict]] = []

        def spy(*args, **kwargs):
            result = perform_check(*args, **kwargs)
            captured.append((result.total_points, kwargs))
            return result

        with force_check_outcome(self.success), patch(SPY, side_effect=spy):
            told = self.telnet(self.ysmay, "standoff read Roadside Toughs")
        self.assertIn("You study them", told)
        total, kwargs = captured[0]
        baseline = _compute_check_breakdown(
            self.ysmay,
            self.read_check,
            target_difficulty=kwargs["target_difficulty"],
            extra_modifiers=kwargs["extra_modifiers"],
            effort_level=None,
            fatigue_penalty=0,
            specialization=None,
            situation_ctx=None,
        ).total_points
        return total, baseline

    def test_the_negotiation_perk_raises_the_read(self) -> None:
        # The standoff's own encounter scene is the active scene at the gate, so the
        # read is a negotiation with no extra setup.
        self.assertEqual(get_active_scene(self.gate), self.encounter.scene)
        total, baseline = self._read_total()
        self.assertEqual(total, baseline + PERK_BONUS)


class CynosureTurnsTheStandoffIntoPreparation(StandoffJourneyBase):
    """Wren holds the Cynosure vow. Ysmay, who does not, displays a frightening technique."""

    def setUp(self) -> None:
        super().setUp()
        ensure_level_ladder()
        self.wren = self.make_player("Wren", room=self.gate)
        CombatParticipantFactory(encounter=self.encounter, character_sheet=self.wren.sheet_data)
        self.vow = CharacterCovenantRoleFactory(
            character_sheet=self.wren.sheet_data,
            covenant=CovenantFactory(),
            covenant_role=CovenantRoleFactory(slug=CYNOSURE_VOW_SLUG),
            engaged=True,
        )
        # The numbers staff authored for Frightened: half a level off social checks for each
        # stack, and one Psychic damage a round for each stack.
        self.dread = ConditionTemplateFactory(
            name="Dread (journey)",
            default_duration_type=DurationType.ROUNDS,
            default_duration_value=3,
            max_stacks=3,
            stack_behavior=StackBehavior.INTENSITY,
        )
        social = CheckCategoryFactory(name="Social")
        CheckTypeFactory(name="Composure", category=social)
        ConditionCheckModifierFactory(
            condition=self.dread, check_type=None, check_category=social, modifier_value=-4
        )
        psychic = DamageTypeFactory(name="Psychic (journey)")
        ConditionDamageOverTimeFactory(
            condition=self.dread, damage_type=psychic, base_damage=1, scales_with_severity=False
        )
        technique = TechniqueFactory(name="Chilling Look (journey)", intensity=11, control=1)
        TechniqueDamageProfileFactory(technique=technique, damage_type=psychic)
        TechniqueAppliedConditionFactory(
            technique=technique, condition=self.dread, target_kind=ConditionTargetKind.ENEMY
        )
        CharacterTechniqueFactory(character=self.sheet, technique=technique)
        CharacterAnimaFactory(character=self.sheet, current=50, maximum=50)
        self.display_approach = StandoffApproachFactory(
            name="Display (journey)", casts_technique=True, ally_condition=self.steadied
        )
        self.tough.level = 5
        self.tough.save(update_fields=["level"])

    def display(self) -> str:
        with force_check_outcome(self.success):
            return self.telnet(
                self.ysmay, f"standoff display Chilling Look (journey) on {self.them}"
            )

    def difficulty(self) -> int:
        group = self.encounter.standoff_groups.get()
        return press_grade(group, self.sheet, self.menace)[0].difficulty

    def dread_on_the_tough(self) -> ConditionInstance | None:
        return ConditionInstance.objects.filter(
            target=self.tough.objectdb, condition=self.dread
        ).first()

    def test_a_display_debuffs_buffs_the_party_and_carries_into_the_fight(self) -> None:
        health = self.tough.health
        before = self.difficulty()

        told = self.display()

        self.assertIn("Success", told)
        self.encounter.refresh_from_db()
        self.assertTrue(is_in_standoff(self.encounter))
        self.tough.refresh_from_db()
        self.assertEqual(self.tough.health, health)
        self.assertIsNotNone(self.dread_on_the_tough())
        self.assertTrue(has_condition(self.ysmay, self.steadied))
        self.assertTrue(has_condition(self.wren, self.steadied))
        self.assertLess(self.difficulty(), before)

        self.telnet(self.ysmay, "standoff fight")
        self.encounter.refresh_from_db()
        self.assertEqual(self.dread_on_the_tough().rounds_remaining, 3)
        with force_every_check_outcome(self.success):
            resolve_round(self.encounter)
        self.tough.refresh_from_db()
        self.assertLess(self.tough.health, health)

    def test_without_an_active_cynosure_a_display_stays_a_display(self) -> None:
        self.vow.engaged = False
        self.vow.save(update_fields=["engaged"])

        self.assertIn("Success", self.display())

        self.assertIsNone(self.dread_on_the_tough())
        self.assertTrue(has_condition(self.ysmay, self.steadied))
        self.assertFalse(has_condition(self.wren, self.steadied))

    def test_a_sub_role_of_the_cynosure_counts(self) -> None:
        self.vow.covenant_role = SubroleCovenantRoleFactory(parent_role=self.vow.covenant_role)
        self.vow.save(update_fields=["covenant_role"])

        self.assertIn("Success", self.display())

        self.assertIsNotNone(self.dread_on_the_tough())
        self.assertTrue(has_condition(self.wren, self.steadied))


class CynosureFacesANamedNpc(CynosureTurnsTheStandoffIntoPreparation):
    """Captain Vael stands there in person: he has a character sheet, and is no participant."""

    them = "Captain Vael"

    def stand_tough(self) -> CombatOpponent:
        persona = CharacterSheetFactory().primary_persona
        persona.name = self.them
        persona.save(update_fields=["name"])
        return CombatOpponentFactory(
            encounter=self.encounter,
            creature_template=self.toughs,
            persona=persona,
            name=self.them,
        )
