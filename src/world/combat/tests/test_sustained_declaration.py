"""Tests for PC sustained-action declaration + the Concentration absorption budget (#2705).

Covers ``roll_sustained_absorption_budget``'s ladder/clamp math and
``declare_action``'s integration: creating, idempotently re-declaring, and
blocking around a ``SustainedAction`` while one is pending (decision D2).

The condition-modifier test is the important one: it proves the 26 authored
Concentration ``ConditionCheckModifier`` rows (lore-repo content, not seeded in
arxii) are actually live via ``perform_check_with_modifiers`` — the same
``collect_check_modifiers`` -> ``condition_contributions`` ->
``get_check_modifier`` chain #2697's ``test_condition_modifies_cast.py`` proved
for standalone technique casts.
"""

from __future__ import annotations

from decimal import Decimal
import re
from unittest import mock

from django.test import TestCase

from world.checks.constants import ModifierLane
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
from world.checks.levels import value_at_level
from world.checks.test_helpers import force_check_outcome
from world.checks.types import round_half_up
from world.combat.constants import CONCENTRATION_CHECK_TYPE_NAME, SustainedKind
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    SustainedActionFactory,
)
from world.combat.models import (
    CombatEncounter,
    CombatParticipant,
    CombatRoundAction,
    SustainedAction,
)
from world.combat.services import (
    _sync_sustained_technique_declaration,
    declare_action,
    resolve_round,
    roll_sustained_absorption_budget,
)
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.fatigue.constants import EffortLevel
from world.magic.factories import (
    EffectTypeFactory,
    GiftFactory,
    RitualFactory,
    TechniqueFactory,
)
from world.scenes.constants import RoundStatus
from world.seeds.modifier_values import seed_level_seam_tables
from world.traits.factories import (
    CheckOutcomeFactory,
    CheckRankFactory,
    ResultChartFactory,
    ResultChartOutcomeFactory,
)
from world.traits.models import ResultChart
from world.vitals.models import CharacterVitals


def _make_declaring_encounter(round_number: int = 1) -> CombatEncounter:
    return CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=round_number)


def _make_participant(encounter: CombatEncounter) -> CombatParticipant:
    participant = CombatParticipantFactory(encounter=encounter)
    CharacterVitals.objects.create(
        character_sheet=participant.character_sheet, health=100, max_health=100
    )
    return participant


class _SustainedTestBase(TestCase):
    """Shared Concentration ``CheckType`` — built with factories (#2705).

    ``Concentration`` is authored ONLY in the lore repo, not in arxii seeds, so
    every test in this module builds its own copy with
    ``CheckTypeFactory``/``CheckCategoryFactory`` rather than relying on seed
    data.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        # The pool reads the barrier-pool lane and the impact grade table (#5424).
        seed_level_seam_tables()
        cls.concentration_category = CheckCategoryFactory(name="sustained-composure-checks")
        cls.concentration_check_type = CheckTypeFactory(
            name=CONCENTRATION_CHECK_TYPE_NAME, category=cls.concentration_category
        )
        cls.gift = GiftFactory()
        cls.effect_type_buff = EffectTypeFactory(name="SustainedBuffEffect", base_power=None)

    def setUp(self) -> None:
        super().setUp()
        # Defensive even for classes that don't create ResultChart rows
        # themselves — the cache is process-global and another test class in
        # this module (the condition-modifier class) does create charts.
        ResultChart.clear_cache()


class SustainedTechniqueDeclarationTests(_SustainedTestBase):
    """declare_action's integration with SustainedAction for windup_rounds > 0."""

    def setUp(self) -> None:
        super().setUp()
        self.encounter = _make_declaring_encounter(round_number=1)
        self.participant = _make_participant(self.encounter)

    def test_windup_technique_creates_sustained_action(self) -> None:
        """A windup_rounds=2 technique creates exactly one SustainedAction with
        resolves_round == declared_round + 2 and no damage-ramp fields (D1)."""
        technique = TechniqueFactory(
            gift=self.gift, effect_type=self.effect_type_buff, windup_rounds=2
        )
        action = declare_action(
            self.participant,
            focused_action=technique,
            effort_level=EffortLevel.MEDIUM,
        )

        self.assertEqual(SustainedAction.objects.count(), 1)
        sustained = SustainedAction.objects.get()
        self.assertEqual(sustained.sustained_kind, SustainedKind.TECHNIQUE)
        self.assertEqual(sustained.technique_id, technique.pk)
        self.assertIsNone(sustained.ritual_id)
        self.assertEqual(sustained.declared_action_id, action.pk)
        self.assertEqual(sustained.declared_round, 1)
        self.assertEqual(sustained.resolves_round, 3)
        self.assertEqual(sustained.downgrades, 0)
        self.assertGreater(sustained.absorption_budget, 0)
        # D1: no damage_scale / ramp field on the row at all.
        self.assertFalse(hasattr(sustained, "damage_scale"))

    def test_windup_rounds_zero_creates_no_sustained_action(self) -> None:
        """windup_rounds=0 is the inertness guarantee: no SustainedAction at all."""
        technique = TechniqueFactory(
            gift=self.gift, effect_type=self.effect_type_buff, windup_rounds=0
        )
        declare_action(
            self.participant,
            focused_action=technique,
            effort_level=EffortLevel.MEDIUM,
        )
        self.assertEqual(SustainedAction.objects.count(), 0)

    def test_redeclaring_same_round_replaces_not_stacks(self) -> None:
        """Re-declaring the same round's action never stacks a second row."""
        technique = TechniqueFactory(
            gift=self.gift, effect_type=self.effect_type_buff, windup_rounds=2
        )
        declare_action(self.participant, focused_action=technique, effort_level=EffortLevel.MEDIUM)
        self.assertEqual(SustainedAction.objects.count(), 1)

        declare_action(self.participant, focused_action=technique, effort_level=EffortLevel.HIGH)
        self.assertEqual(SustainedAction.objects.count(), 1)

    def test_redeclaring_to_non_windup_technique_clears_sustained_action(self) -> None:
        """Switching to a non-windup technique on re-declaration clears the row."""
        windup_technique = TechniqueFactory(
            gift=self.gift, effect_type=self.effect_type_buff, windup_rounds=2
        )
        declare_action(
            self.participant, focused_action=windup_technique, effort_level=EffortLevel.MEDIUM
        )
        self.assertEqual(SustainedAction.objects.count(), 1)

        instant_technique = TechniqueFactory(
            gift=self.gift, effect_type=self.effect_type_buff, windup_rounds=0
        )
        declare_action(
            self.participant, focused_action=instant_technique, effort_level=EffortLevel.MEDIUM
        )
        self.assertEqual(SustainedAction.objects.count(), 0)

    def test_declaring_in_intervening_round_raises(self) -> None:
        """Declaring while a SustainedAction is pending raises, naming the held subject (D2)."""
        technique = TechniqueFactory(
            gift=self.gift, effect_type=self.effect_type_buff, windup_rounds=2
        )
        declare_action(self.participant, focused_action=technique, effort_level=EffortLevel.MEDIUM)
        sustained = SustainedAction.objects.get()

        # Advance to the next round — still strictly before resolves_round (3).
        self.encounter.round_number = 2
        self.encounter.save(update_fields=["round_number"])

        with self.assertRaisesRegex(ValueError, re.escape(sustained.subject_name)):
            declare_action(self.participant, effort_level=EffortLevel.MEDIUM)

    @mock.patch("world.scenes.interaction_services._broadcast_to_location")
    @mock.patch("world.combat.services._run_combat_technique_pipeline")
    def test_declaring_on_own_maturation_round_raises_and_resolve_round_survives(
        self,
        mock_pipeline,
        mock_broadcast,  # noqa: ARG002
    ) -> None:
        """Off-by-one regression (#2705 adversarial review, Fix 1).

        The guard used to filter ``resolves_round__gt``, so the participant's
        OWN maturation round (``resolves_round == round_number``) was open:
        ``declare_action`` would succeed there, ``update_or_create`` would
        make a ``CombatRoundAction(participant, round_number)``, and
        ``_mature_sustained_technique``'s bare ``.objects.create()`` for that
        same ``(participant, round_number)`` would then collide with
        ``unique_action_per_participant_per_round`` -- an uncaught
        ``IntegrityError`` that aborts ``resolve_round`` for the entire
        encounter, not just this participant.

        ``_run_combat_technique_pipeline`` is patched (mirrors
        ``test_sustained_maturation.SustainedDeclaringRoundSkipTests``) so the
        matured clone's own resolution doesn't need a fully-wired magic
        action_template/check pipeline -- this test only cares that maturation
        itself does not crash on the round-3 boundary.
        """
        from world.combat.types import CombatTechniqueResult
        from world.magic.types import TechniqueUseResult

        mock_pipeline.return_value = CombatTechniqueResult(
            damage_results=[],
            applied_conditions=[],
            technique_use_result=mock.MagicMock(
                spec=TechniqueUseResult,
                resolution_result=None,
                runtime_intensity=0,
                power_parts=(),
            ),
        )

        # An ACTIVE ENEMY opponent with no threat_pool keeps
        # _check_encounter_completion from closing the encounter (an
        # encounter with zero active ENEMY opponents auto-completes) while
        # select_npc_actions skips it entirely (it excludes
        # threat_pool__isnull=True) -- this test only wants to exercise
        # sustained-action maturation, not the full completion/aftermath path.
        CombatOpponentFactory(encounter=self.encounter, threat_pool=None)

        technique = TechniqueFactory(
            gift=self.gift, effect_type=self.effect_type_buff, windup_rounds=2
        )
        declare_action(self.participant, focused_action=technique, effort_level=EffortLevel.MEDIUM)
        sustained = SustainedAction.objects.get()
        self.assertEqual(sustained.resolves_round, 3)

        # Advance straight to round 3 -- the participant's own maturation
        # round -- while still DECLARING.
        self.encounter.round_number = 3
        self.encounter.save(update_fields=["round_number"])

        with self.assertRaisesRegex(ValueError, re.escape(sustained.subject_name)):
            declare_action(self.participant, effort_level=EffortLevel.MEDIUM)

        # Before the fix, the block above would not have raised at all, and
        # this call would crash with an IntegrityError. After the fix, no
        # colliding round-3 CombatRoundAction was ever created, so maturation
        # cleanly clones the declaring action into round 3.
        resolve_round(self.encounter)

        self.assertFalse(SustainedAction.objects.filter(pk=sustained.pk).exists())


class SustainedTechniqueSyncScopingTests(_SustainedTestBase):
    """Fix 2a (#2705 adversarial review): the sync's blanket delete must be
    scoped to ``sustained_kind=TECHNIQUE`` — a RITUAL row for the same
    ``(participant, declared_round)`` is created through a completely
    different seam (``try_declare_sustained_ritual``, not ``declare_action``)
    and must survive being synced against.

    Exercises ``_sync_sustained_technique_declaration`` directly rather than
    through ``declare_action`` — Fix 2b's extension of
    ``_validate_no_pending_sustained`` now blocks a same-round RITUAL
    commitment from ever reaching this sync step via the real
    ``declare_action`` path, so the scoping itself can only be proven at this
    level (defense in depth: both the guard AND the scoped delete are
    independently correct).
    """

    def setUp(self) -> None:
        super().setUp()
        self.encounter = _make_declaring_encounter(round_number=1)
        self.participant = _make_participant(self.encounter)

    def test_sync_does_not_delete_a_same_round_ritual_commitment(self) -> None:
        ritual = RitualFactory()
        ritual_sustained = SustainedActionFactory(
            encounter=self.encounter,
            participant=self.participant,
            sustained_kind=SustainedKind.RITUAL,
            technique=None,
            ritual=ritual,
            declared_action=None,
            declared_round=self.encounter.round_number,
            resolves_round=self.encounter.round_number + 2,
            absorption_budget=3,
        )

        action = CombatRoundAction.objects.create(
            participant=self.participant,
            round_number=self.encounter.round_number,
            is_ready=False,
        )

        # Simulates declare_action's unconditional sync call with no
        # (non-windup) technique focused — the shape that, pre-fix, deleted
        # ANY same-round SustainedAction regardless of kind.
        _sync_sustained_technique_declaration(self.participant, action, None)

        self.assertTrue(SustainedAction.objects.filter(pk=ritual_sustained.pk).exists())
        self.assertEqual(SustainedAction.objects.get().sustained_kind, SustainedKind.RITUAL)


class SustainedAbsorptionPoolTests(_SustainedTestBase):
    """roll_sustained_absorption_budget sizes a pool of damage from the level and the roll."""

    def setUp(self) -> None:
        super().setUp()
        self.encounter = _make_declaring_encounter(round_number=1)
        self.participant = _make_participant(self.encounter)

    @staticmethod
    def _pool_at(level: str) -> int:
        return round_half_up(value_at_level(Decimal(level), ModifierLane.BARRIER_POOL))

    def test_pool_is_the_lane_value_at_the_level_plus_the_roll_share(self) -> None:
        # The grade's share of a level comes from the impact grade table (0, 0.3, 1).
        cases = [(0, self._pool_at("3")), (1, self._pool_at("3.3")), (2, self._pool_at("4"))]
        for success_level, expected_pool in cases:
            with self.subTest(success_level=success_level):
                outcome = CheckOutcomeFactory(success_level=success_level)
                with force_check_outcome(outcome):
                    pool, returned_outcome = roll_sustained_absorption_budget(
                        self.participant, level=3
                    )
                self.assertEqual(pool, expected_pool)
                self.assertEqual(returned_outcome, outcome)

    def test_a_failed_roll_adds_nothing_to_the_pool(self) -> None:
        outcome = CheckOutcomeFactory(success_level=-9)
        with force_check_outcome(outcome):
            pool, _ = roll_sustained_absorption_budget(self.participant, level=3)
        self.assertEqual(pool, self._pool_at("3"))

    def test_a_higher_level_holds_a_bigger_pool(self) -> None:
        outcome = CheckOutcomeFactory(success_level=0)
        with force_check_outcome(outcome):
            small, _ = roll_sustained_absorption_budget(self.participant, level=1)
            large, _ = roll_sustained_absorption_budget(self.participant, level=5)
        self.assertGreater(large, small)


class SustainedAbsorptionConditionModifierTests(_SustainedTestBase):
    """The payoff test: a real ConditionCheckModifier on Concentration moves the budget.

    Every other trait/aspect/capability/perk contribution is 0 for a bare test
    character with no CharacterClassLevel/CharacterPathHistory/CheckTypeTrait/
    CheckTypeCapabilityModifier rows (verified against ``_compute_check_
    breakdown``'s callees), so the participant's baseline ``total_points`` is exactly the
    level-1 term, half of the level-1 baseline (#5093) — deterministic,
    no forced outcome needed. A rank's threshold is never negative (no negative tiers),
    so the setup uses ONE rank whose level-1 baseline is 1: half of 1 rounds half up
    to 1, so baseline total_points (1) qualifies for it
    (``rank_difference=1`` against ``target_difficulty=0``'s implicit rank 0),
    while a modifier that pushes the total below 0 makes NO rank qualify
    (``CheckRank.get_rank_for_points`` returns ``None``, which the breakdown
    formula treats as rank 0 — ``rank_difference=0``). Two ResultCharts with a
    single 1-100 roll-band make the outcome independent of the dice roll — so
    this test exercises the REAL ``perform_check_with_modifiers`` ->
    ``collect_check_modifiers`` -> ``condition_contributions`` ->
    ``get_check_modifier`` chain end to end, not a forced outcome
    (``force_check_outcome`` bypasses modifiers entirely, which is exactly why
    the ladder tests above use it and this one does not).
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.rank_baseline = CheckRankFactory(rank=1, min_points=1, name="SustainedBaseline")
        cls.outcome_success = CheckOutcomeFactory(
            name="Sustained Concentration Success", success_level=1
        )
        cls.outcome_failure = CheckOutcomeFactory(
            name="Sustained Concentration Failure", success_level=-3
        )
        # rank_difference=1: baseline total_points (1) reaches rank_baseline
        # while target_difficulty=0 stays at the implicit rank 0.
        cls.chart_at_baseline = ResultChartFactory(rank_difference=1, name="SustainedAtBaseline")
        ResultChartOutcomeFactory(
            chart=cls.chart_at_baseline, outcome=cls.outcome_success, min_roll=1, max_roll=100
        )
        # rank_difference=0: a large enough negative modifier drops total_points
        # below 0, so no CheckRank qualifies and the roller falls back to rank 0.
        cls.chart_below_baseline = ResultChartFactory(
            rank_difference=0, name="SustainedBelowBaseline"
        )
        ResultChartOutcomeFactory(
            chart=cls.chart_below_baseline, outcome=cls.outcome_failure, min_roll=1, max_roll=100
        )

    def setUp(self) -> None:
        super().setUp()
        self.encounter = _make_declaring_encounter(round_number=1)
        self.participant = _make_participant(self.encounter)

    def test_condition_modifier_lowers_budget(self) -> None:
        budget_without, _ = roll_sustained_absorption_budget(self.participant)
        # rank_difference 1 -> chart_at_baseline -> success_level=1, which adds its grade's share.
        self.assertGreater(budget_without, 0)

        stressed = ConditionTemplateFactory(name="stressed-sustained-e2e")
        ConditionCheckModifierFactory(
            condition=stressed,
            check_type=self.concentration_check_type,
            check_category=None,
            modifier_value=-10,
        )
        ConditionInstanceFactory(
            target=self.participant.character_sheet.character,
            condition=stressed,
        )

        budget_with, _ = roll_sustained_absorption_budget(self.participant)
        # total_points = 1 - 10 = -9: no CheckRank qualifies, rank_difference
        # drops to 0 -> chart_below_baseline -> success_level=-3, which adds no share.
        self.assertLess(budget_with, budget_without)
