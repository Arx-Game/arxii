"""A PC's strike re-checks reach live at resolution (#4607, slice 2 of #4576).

NPCs move in their own slots, so a target a PC declared against may have left reach by
the PC's slot. A single target out of reach fizzles with a narration line and costs
nothing; an area cast keeps only the targets still in reach; unplaced combatants stay
lenient. Driven through ``resolve_round`` with a real technique and a real pipeline.

The slot asks the technique's target prerequisites (#1793) the same way: a target, or the
caster of a self-targeted cast, that does not qualify fizzles that one cast for free.
"""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase, tag
from evennia.objects.models import ObjectDB

from actions.constants import ActionTargetType
from actions.factories import ActionTemplateFactory
from world.areas.positioning.services import connect_positions, create_position, place_in_position
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import make_check_result
from world.combat.constants import ActionCategory
from world.combat.factories import CombatOpponentFactory
from world.combat.models import CombatRoundAction, CombatRoundActionTarget
from world.combat.services import declare_action, resolve_round
from world.combat.services.rounds.waiting_strikes import _pc_waiter_eligible
from world.combat.test_helpers import FightSetup
from world.fatigue.constants import EffortLevel
from world.fatigue.models import FatiguePool
from world.magic.constants import TechniqueReach
from world.magic.factories import (
    BinaryEffectTypeFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
)
from world.magic.models import CharacterAnima
from world.mechanics.constants import PropertyHolder
from world.mechanics.factories import (
    AerialPropertyFactory,
    CharacterEngagementFactory,
    ObjectPropertyFactory,
    PrerequisiteFactory,
)
from world.scenes.constants import RoundStatus
from world.scenes.models import Interaction

FIZZLE_SUFFIX = "'s strike finds no one in reach."
# What the room reads of a cast stopped before it went off (#4801).
FALTERS_SUFFIX = " falters before it can be cast."
# The sentence a cast outside a fight is refused with (`validate_cast_target`, #1793).
NOT_THIS_TARGET = "Target does not meet this technique's targeting requirement."


def _hit(*args, **kwargs):
    return make_check_result(2)


class PcLiveReachTests(FightSetup, TestCase):
    """Area casts and unplaced pairs; no journey casts an area technique.

    The single-target reach fizzle and in-reach cases are journeys now
    (``HobbsStrikeFindsNoOne``). The two target-prerequisite tests at the end are the
    failing-first evidence of a bug fix, kept beside the journeys that cover the same rule.
    Uses setUp: factories create Evennia objects, which setUpTestData cannot deepcopy."""

    fight_options = {"opponents": 0, "pc_anima": 20}

    def setUp(self) -> None:
        super().setUp()
        self.room = self.encounter.room
        self.pos_a = create_position(self.room, "live_reach_a")
        self.pos_b = create_position(self.room, "live_reach_b")
        connect_positions(self.pos_a, self.pos_b, is_passable=True)

        CharacterEngagementFactory(character=self.sheet)
        self.caster = self.sheet.character
        self.caster.move_to(self.room, quiet=True)

    def _technique(self, *, reach: str = TechniqueReach.SAME, target_type=None):
        kwargs = {"target_type": target_type} if target_type else {}
        technique = TechniqueFactory(
            gift=GiftFactory(),
            effect_type=EffectTypeFactory(name=f"LiveReach{reach}", base_power=20),
            action_category=ActionCategory.PHYSICAL,
            reach=reach,
            anima_cost=3,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
            damage_profile=False,
            **kwargs,
        )
        TechniqueDamageProfileFactory(technique=technique)
        return technique

    def _opponent(self):
        opponent = CombatOpponentFactory(encounter=self.encounter)
        return opponent, ObjectDB.objects.get(pk=opponent.objectdb_id)

    def _anima(self) -> int:
        return CharacterAnima.objects.get(character=self.sheet).current

    def _fatigue(self) -> int:
        pool = FatiguePool.objects.filter(character_sheet=self.sheet).first()
        return pool.physical_current if pool else 0

    def _lines(self) -> list[str]:
        return [
            i.content
            for i in Interaction.objects.filter(scene=self.encounter.scene)
            if FIZZLE_SUFFIX in i.content
        ]

    def _persona_name(self) -> str:
        from world.scenes.services import active_persona_for_sheet

        return active_persona_for_sheet(self.sheet).name

    def test_unplaced_pair_stays_lenient(self) -> None:
        technique = self._technique(reach=TechniqueReach.SAME)
        opponent, _ = self._opponent()
        declare_action(
            self.participant,
            focused_action=technique,
            focused_category=ActionCategory.PHYSICAL,
            effort_level=EffortLevel.MEDIUM,
            focused_opponent_target=opponent,
        )
        anima_before = self._anima()

        resolve_round(self.encounter, offense_check_fn=_hit)

        self.assertLess(self._anima(), anima_before)
        self.assertEqual(self._lines(), [])

    def _declare_area(self, technique, opponents) -> CombatRoundAction:
        action = declare_action(
            self.participant,
            focused_action=technique,
            focused_category=ActionCategory.PHYSICAL,
            effort_level=EffortLevel.MEDIUM,
            focused_opponent_target=opponents[0],
        )
        for opp in opponents:
            CombatRoundActionTarget.objects.get_or_create(action=action, opponent=opp)
        return action

    def test_area_cast_keeps_only_targets_in_reach(self) -> None:
        technique = self._technique(reach=TechniqueReach.SAME, target_type=ActionTargetType.AREA)
        near, near_od = self._opponent()
        far, far_od = self._opponent()
        place_in_position(self.caster, self.pos_a)
        place_in_position(near_od, self.pos_a)
        place_in_position(far_od, self.pos_a)
        self._declare_area(technique, [near, far])
        place_in_position(far_od, self.pos_b)
        near_before, far_before = near.health, far.health
        anima_before = self._anima()

        resolve_round(self.encounter, offense_check_fn=_hit)

        near.refresh_from_db()
        far.refresh_from_db()
        self.assertLess(near.health, near_before)
        self.assertEqual(far.health, far_before)
        self.assertLess(self._anima(), anima_before)
        self.assertEqual(self._lines(), [])

    def test_area_cast_with_no_one_left_in_reach_fizzles_free(self) -> None:
        technique = self._technique(reach=TechniqueReach.SAME, target_type=ActionTargetType.AREA)
        first, first_od = self._opponent()
        second, second_od = self._opponent()
        place_in_position(self.caster, self.pos_a)
        place_in_position(first_od, self.pos_a)
        place_in_position(second_od, self.pos_a)
        self._declare_area(technique, [first, second])
        place_in_position(first_od, self.pos_b)
        place_in_position(second_od, self.pos_b)
        first_before, second_before = first.health, second.health
        anima_before, fatigue_before = self._anima(), self._fatigue()

        resolve_round(self.encounter, offense_check_fn=_hit)

        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.health, second.health), (first_before, second_before))
        self.assertEqual(self._anima(), anima_before)
        self.assertEqual(self._fatigue(), fatigue_before)
        self.assertEqual(self._lines(), [f"{self._persona_name()}{FIZZLE_SUFFIX}"])

    def _only_reaches_the_airborne(self, technique) -> None:
        """Staff gate the technique on a property its target must hold (#1793)."""
        technique.target_prerequisites.add(
            PrerequisiteFactory(
                property=AerialPropertyFactory(), property_holder=PropertyHolder.TARGET
            )
        )

    def _resolve_and_hear_the_caster(self) -> list[str]:
        """Resolve the round; return the plain lines the caster was told once it committed."""
        with (
            patch.object(self.caster, "msg") as told,
            self.captureOnCommitCallbacks(execute=True),
        ):
            resolve_round(self.encounter, offense_check_fn=_hit)
        return [call.args[0] for call in told.call_args_list if call.args]

    def _faltered_rows(self) -> list[str]:
        return [
            i.content
            for i in Interaction.objects.filter(scene=self.encounter.scene)
            if FALTERS_SUFFIX in i.content
        ]

    @tag("regression")
    def test_a_target_that_does_not_qualify_fizzles_the_cast_free(self) -> None:
        """Regression for #6227. The cast raised out of ``resolve_round``, so the whole
        round failed for everybody instead of this one cast faltering at no cost."""
        technique = self._technique()
        self._only_reaches_the_airborne(technique)
        opponent, _ = self._opponent()
        declare_action(
            self.participant,
            focused_action=technique,
            focused_category=ActionCategory.PHYSICAL,
            effort_level=EffortLevel.MEDIUM,
            focused_opponent_target=opponent,
        )
        health_before = opponent.health
        anima_before, fatigue_before = self._anima(), self._fatigue()

        told = self._resolve_and_hear_the_caster()

        opponent.refresh_from_db()
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.status, RoundStatus.BETWEEN_ROUNDS)
        self.assertEqual(opponent.health, health_before)
        self.assertEqual(self._anima(), anima_before)
        self.assertEqual(self._fatigue(), fatigue_before)
        self.assertEqual(
            self._faltered_rows(), [f"{self._persona_name()}’s {technique.name}{FALTERS_SUFFIX}"]
        )
        self.assertIn(NOT_THIS_TARGET, told)

    @tag("regression")
    def test_a_self_cast_its_caster_does_not_qualify_for_fizzles_free(self) -> None:
        """Regression for #6227. A self-targeted cast names no target, and the caster is
        the one the requirement is asked of: it failed the whole round the same way."""
        technique = TechniqueFactory(
            gift=GiftFactory(),
            effect_type=BinaryEffectTypeFactory(),
            target_type=ActionTargetType.SELF,
            action_category=ActionCategory.PHYSICAL,
            anima_cost=3,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
            damage_profile=False,
        )
        self._only_reaches_the_airborne(technique)
        self._opponent()  # somebody to fight, so the round does not end the fight
        declare_action(
            self.participant,
            focused_action=technique,
            focused_category=ActionCategory.PHYSICAL,
            effort_level=EffortLevel.MEDIUM,
        )
        anima_before, fatigue_before = self._anima(), self._fatigue()

        told = self._resolve_and_hear_the_caster()

        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.status, RoundStatus.BETWEEN_ROUNDS)
        self.assertEqual(self._anima(), anima_before)
        self.assertEqual(self._fatigue(), fatigue_before)
        self.assertEqual(
            self._faltered_rows(), [f"{self._persona_name()}’s {technique.name}{FALTERS_SUFFIX}"]
        )
        self.assertIn(NOT_THIS_TARGET, told)

    def test_a_waiting_strike_keeps_waiting_for_a_mover_that_qualifies(self) -> None:
        """A mover its technique cannot be cast at does not use the held strike up."""
        technique = self._technique()
        self._only_reaches_the_airborne(technique)
        opponent, body = self._opponent()
        action = CombatRoundAction(participant=self.participant, focused_action=technique)

        self.assertFalse(_pc_waiter_eligible(action, opponent))
        ObjectPropertyFactory(object=body, property=AerialPropertyFactory())
        self.assertTrue(_pc_waiter_eligible(action, opponent))
