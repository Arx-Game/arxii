"""Tests for the technique combat-power evaluator's remaining valuators (#3279 Task 2).

Covers the buff/control/mitigation/heal/dispel/capability valuators Task 1 left
unimplemented: the team-damage-percent buff lane, the technique-level hard-control
estimate, the mitigation PARSE (regression-tested against the real shipped Defend
content — the plan's "key regression tripwire"), treatment healing (capped),
dispel/capability-grant zero-valued rows, and the UNPRICEABLE fallback for an
unrecognized protective family. The damage valuator + power/anima plumbing are
covered by ``test_technique_power_eval.py`` (Task 1) and are not repeated here.
"""

from __future__ import annotations

from unittest import mock

from django.test import TestCase, tag

from flows.constants import EventName
from flows.consts import FlowActionChoices
from flows.factories import (
    FlowDefinitionFactory,
    FlowStepDefinitionFactory,
    TriggerDefinitionFactory,
)
from world.combat.defend_content import DEFEND_PASSIVE_NAME, ensure_defend_content
from world.conditions.factories import (
    ConditionModifierEffectFactory,
    ConditionTemplateFactory,
    TreatmentTemplateFactory,
)
from world.magic.constants import (
    PCT_PER_POWER_TENTHS,
    TEAM_BUFF_LANE_CAP_PERCENT,
    TechniqueFunction,
)
from world.magic.factories import (
    TechniqueAppliedConditionFactory,
    TechniqueCapabilityGrantFactory,
    TechniqueFactory,
    TechniqueFunctionTagFactory,
    TechniqueMoraleEffectFactory,
    TechniqueRemovedConditionFactory,
)
from world.magic.models.techniques import ConditionTargetKind, Technique, TechniqueTreatment
from world.magic.services import technique_power_eval
from world.magic.services.targeting import protective_magnitude
from world.magic.services.technique_power_eval import (
    _MatchupBand,
    _morale_valuation,
    evaluate_technique,
)
from world.magic.types.technique_power import (
    FLAG_NOT_COMBAT_POWER,
    EvalContext,
    ReferenceFrame,
    ValuationProvenance,
)
from world.mechanics.factories import (
    ModifierCategoryFactory,
    ModifierTargetFactory,
    TeamDamagePercentTargetFactory,
)
from world.seeds.modifier_values import seed_modifier_value_tables
from world.traits.factories import (
    CheckOutcomeFactory,
    CheckRankFactory,
    ResultChartFactory,
    ResultChartOutcomeFactory,
    TraitFactory,
)
from world.traits.models import ResultChart, TraitType

# PayloadValuation.kind values this suite filters on (a free string field, not a
# TextChoices — named constants here per the string-literal lint rule).
_KIND_BUFF = "buff"
_KIND_CONTROL = "control"
_KIND_MITIGATION = "mitigation"
_KIND_HEAL = "heal"
_KIND_DISPEL = "dispel"
_KIND_CAPABILITY = "capability"


class TechniquePowerEvalValuatorTestCase(TestCase):
    """Shared even-split SL1/SL3 matchup chart, mirroring Task 1's test setup."""

    @classmethod
    def setUpTestData(cls) -> None:
        # rank=0/min_points=0 puts EvalContext's default roller_points=25 and
        # target_difficulty=25 at the same rank -> rank_difference=0.
        CheckRankFactory(rank=0, min_points=0)
        # The seeded level tables carry the damage and healing ranges and the impact shares.
        seed_modifier_value_tables()

        cls.sl1 = CheckOutcomeFactory(name="Partial", success_level=1)
        cls.sl3 = CheckOutcomeFactory(name="Full", success_level=3)
        chart = ResultChartFactory(rank_difference=0, name="Even")
        ResultChartOutcomeFactory(chart=chart, outcome=cls.sl1, min_roll=1, max_roll=50)
        ResultChartOutcomeFactory(chart=chart, outcome=cls.sl3, min_roll=51, max_roll=100)

    def setUp(self) -> None:
        # ResultChart._chart_cache is a process-level dict, not transaction-scoped.
        ResultChart.clear_cache()

    def _technique(self, **kwargs) -> Technique:
        kwargs.setdefault("intensity", 4)
        kwargs.setdefault("damage_profile", False)
        return TechniqueFactory(**kwargs)


class BotchImmunePricingTests(TestCase):
    """#4386: "Cannot botch" prices both the base and the modifier-shifted roll.

    Pure preview math with no player-facing seam, so it stays a unit test.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        CheckRankFactory(rank=0, min_points=0)
        chart = ResultChartFactory(rank_difference=0, name="BotchEven")
        for name, level, low, high in (
            ("Botch", -2, 1, 10),
            ("Miss", -1, 11, 50),
            ("Hit", 1, 51, 100),
        ):
            ResultChartOutcomeFactory(
                chart=chart,
                outcome=CheckOutcomeFactory(name=name, success_level=level),
                min_roll=low,
                max_roll=high,
            )

    def setUp(self) -> None:
        ResultChart.clear_cache()

    def test_base_and_shifted_bands_both_carry_no_botch_band(self) -> None:
        technique = TechniqueFactory(intensity=4, damage_profile=False)
        condition = ConditionTemplateFactory(default_duration_value=3)
        ConditionModifierEffectFactory(
            condition=condition, modifier_target=ModifierTargetFactory(), value=-20
        )
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=condition,
            target_kind=ConditionTargetKind.SELF,
            minimum_success_level=1,
        )
        reference = ReferenceFrame(outgoing_dpr=20.0, incoming_dpr=15.0, source_label="test")
        real_bands = technique_power_eval._matchup_bands
        calls: list[tuple[EvalContext, list[_MatchupBand]]] = []

        def spy(context: EvalContext) -> list[_MatchupBand]:
            bands = real_bands(context)
            calls.append((context, bands))
            return bands

        with mock.patch.object(technique_power_eval, "_matchup_bands", side_effect=spy):
            evaluate_technique(technique, EvalContext(level=10, botch_immune=True), reference)

        shifted = [context for context, _ in calls if context.roll_modifier != 0]
        self.assertTrue(shifted, "the modifier row never priced a shifted roll")
        for context, bands in calls:
            self.assertTrue(context.botch_immune)
            self.assertFalse([band for band in bands if band.success_level <= -2])


class TeamDamagePercentLaneTests(TechniquePowerEvalValuatorTestCase):
    """1a: the bounded team-damage-percent buff lane (#3279)."""

    def test_ally_buff_matches_hand_computed_percent_x_outgoing_dpr_x_duration(self) -> None:
        technique = self._technique(intensity=40)
        condition = ConditionTemplateFactory(default_duration_value=3)
        ConditionModifierEffectFactory(
            condition=condition,
            modifier_target=TeamDamagePercentTargetFactory(),
            scales_with_severity=True,
        )
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=condition,
            target_kind=ConditionTargetKind.ALLY,
            minimum_success_level=1,
        )
        context = EvalContext(level=10)
        reference = ReferenceFrame(outgoing_dpr=20.0, incoming_dpr=15.0, source_label="test")

        report = evaluate_technique(technique, context, reference)

        # Hand-computed: raw = power * PCT_PER_POWER_TENTHS / 10 / level; clamp 1..cap.
        raw = technique.intensity * PCT_PER_POWER_TENTHS / 10 / context.level
        percent = max(1, min(TEAM_BUFF_LANE_CAP_PERCENT, round(raw)))
        # duration is constant (base_duration_rounds=None -> condition default, no
        # power/SL scaling authored) across both bands, whose probabilities sum to 1.
        expected_duration = condition.default_duration_value
        expected_value = (percent / 100.0) * reference.outgoing_dpr * expected_duration

        buff_rows = [v for v in report.valuations if v.kind == _KIND_BUFF]
        self.assertEqual(len(buff_rows), 1)
        self.assertAlmostEqual(buff_rows[0].value, expected_value, places=6)
        self.assertEqual(buff_rows[0].provenance, ValuationProvenance.FORMULA)


@tag("regression")
class PricingTheStacksATechniqueGives(TechniquePowerEvalValuatorTestCase):
    """A technique that gives 3 stacks is priced for 3 (#5647)."""

    def _price(self, target, value: int, *, stack_count: int, scales: bool) -> float:
        """What a buff worth ``value`` a stack is priced at when it gives ``stack_count``."""
        technique = self._technique()
        condition = ConditionTemplateFactory(default_duration_value=3, max_stacks=3)
        ConditionModifierEffectFactory(
            condition=condition,
            modifier_target=target,
            value=value,
            scales_with_severity=scales,
        )
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=condition,
            target_kind=ConditionTargetKind.SELF,
            stack_count=stack_count,
        )
        reference = ReferenceFrame(outgoing_dpr=20.0, incoming_dpr=15.0, source_label="test")
        report = evaluate_technique(technique, EvalContext(level=10), reference)
        (buff,) = [v for v in report.valuations if v.kind == _KIND_BUFF]
        return buff.value

    def test_three_stacks_are_priced_as_three_times_the_effect(self) -> None:
        """Regression for #5647. The price was the same for 1 stack and for 3."""
        swordplay = ModifierTargetFactory(name="PricedSwordplay")
        three_stacks = self._price(swordplay, 5, stack_count=3, scales=False)
        self.assertEqual(three_stacks, self._price(swordplay, 15, stack_count=1, scales=False))
        self.assertGreater(three_stacks, self._price(swordplay, 5, stack_count=1, scales=False))

        lane = TeamDamagePercentTargetFactory()
        one_stack = self._price(lane, 1, stack_count=1, scales=True)
        self.assertAlmostEqual(self._price(lane, 1, stack_count=3, scales=True), one_stack * 3)


class HardControlTests(TechniquePowerEvalValuatorTestCase):
    """2b: HOLD/FEAR/DISTRACTION hard-control estimate, once per technique (#3279)."""

    def test_hold_tag_values_expected_duration_x_incoming_dpr(self) -> None:
        technique = self._technique(intensity=5)
        TechniqueFunctionTagFactory(technique=technique, function=TechniqueFunction.HOLD)
        condition = ConditionTemplateFactory(default_duration_value=4)
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=condition,
            target_kind=ConditionTargetKind.ENEMY,
            minimum_success_level=1,
        )
        context = EvalContext()
        reference = ReferenceFrame(outgoing_dpr=10.0, incoming_dpr=12.0, source_label="test")

        report = evaluate_technique(technique, context, reference)

        control_rows = [v for v in report.valuations if v.kind == _KIND_CONTROL]
        self.assertEqual(len(control_rows), 1)
        expected_value = condition.default_duration_value * reference.incoming_dpr
        self.assertAlmostEqual(control_rows[0].value, expected_value, places=6)
        self.assertEqual(control_rows[0].provenance, ValuationProvenance.ESTIMATE)

        # The underlying ENEMY row itself carries no DoT/modifier -> UNPRICEABLE,
        # separate from (in addition to) the technique-level control row.
        unpriceable_rows = [
            v for v in report.valuations if v.provenance == ValuationProvenance.UNPRICEABLE
        ]
        self.assertEqual(len(unpriceable_rows), 1)

    def test_no_control_row_without_function_tag(self) -> None:
        technique = self._technique(intensity=5)
        condition = ConditionTemplateFactory(default_duration_value=4)
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=condition,
            target_kind=ConditionTargetKind.ENEMY,
            minimum_success_level=1,
        )
        context = EvalContext()
        reference = ReferenceFrame(outgoing_dpr=10.0, incoming_dpr=12.0, source_label="test")

        report = evaluate_technique(technique, context, reference)

        self.assertFalse([v for v in report.valuations if v.kind == _KIND_CONTROL])


class MitigationParseTests(TechniquePowerEvalValuatorTestCase):
    """3: mitigation PARSE, regression-tested against the shipped Defend content."""

    def test_defend_content_parses_to_multiply_half_regression(self) -> None:
        """THE key regression tripwire: shipped Defend content must parse as 0.5x."""
        ensure_defend_content()
        technique = Technique.objects.get(name=DEFEND_PASSIVE_NAME)
        row = technique.condition_applications.get()

        magnitude = protective_magnitude(row.condition)

        self.assertIsNotNone(magnitude)
        self.assertEqual(magnitude.mode, "multiply")
        self.assertEqual(magnitude.factor, 0.5)

    def test_defend_content_values_as_50_percent_mitigation(self) -> None:
        ensure_defend_content()
        technique = Technique.objects.get(name=DEFEND_PASSIVE_NAME)
        context = EvalContext()
        reference = ReferenceFrame(outgoing_dpr=0.0, incoming_dpr=30.0, source_label="test")

        report = evaluate_technique(technique, context, reference)

        mitigation_rows = [v for v in report.valuations if v.kind == _KIND_MITIGATION]
        self.assertEqual(len(mitigation_rows), 1)
        self.assertEqual(mitigation_rows[0].provenance, ValuationProvenance.PARSED)
        # Shielded's default_duration_value=1, no power/SL scaling authored -> duration
        # is constant 1 across both bands, whose probabilities sum to 1.
        expected_value = 0.5 * reference.incoming_dpr * 1
        self.assertAlmostEqual(mitigation_rows[0].value, expected_value, places=6)
        # Defend carries no damage profile, so baseline_de is exactly the mitigation.
        self.assertAlmostEqual(report.baseline_de, expected_value, places=6)

    def test_unrecognized_protective_family_is_unpriceable(self) -> None:
        condition = ConditionTemplateFactory()
        flow = FlowDefinitionFactory()
        FlowStepDefinitionFactory(
            flow=flow,
            action=FlowActionChoices.CALL_SERVICE_FUNCTION,
            variable_name="world.magic.services.effect_handlers.absorb_pool",
            parameters={},
        )
        trigger = TriggerDefinitionFactory(flow_definition=flow, event_name=EventName.EXAMINED)
        condition.reactive_triggers.add(trigger)

        self.assertIsNone(protective_magnitude(condition))

        technique = self._technique(intensity=4)
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=condition,
            target_kind=ConditionTargetKind.SELF,
            minimum_success_level=1,
        )
        context = EvalContext()
        reference = ReferenceFrame(outgoing_dpr=10.0, incoming_dpr=10.0, source_label="test")

        report = evaluate_technique(technique, context, reference)

        matching = [v for v in report.valuations if v.label == condition.name]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0].provenance, ValuationProvenance.UNPRICEABLE)
        self.assertEqual(matching[0].value, 0.0)


class DispelAndCapabilityGrantTests(TechniquePowerEvalValuatorTestCase):
    """5 + 6: dispel is never priced; capability grants are explicitly inert."""

    def test_dispel_row_is_unpriced_and_names_removed_conditions(self) -> None:
        technique = self._technique(intensity=3)
        removed = ConditionTemplateFactory(name="Charmed")
        TechniqueRemovedConditionFactory(technique=technique, condition=removed)
        context = EvalContext()
        reference = ReferenceFrame(outgoing_dpr=1.0, incoming_dpr=1.0, source_label="test")

        report = evaluate_technique(technique, context, reference)

        dispel_rows = [v for v in report.valuations if v.kind == _KIND_DISPEL]
        self.assertEqual(len(dispel_rows), 1)
        self.assertEqual(dispel_rows[0].value, 0.0)
        self.assertEqual(dispel_rows[0].provenance, ValuationProvenance.UNPRICED_DISPEL)
        self.assertIn("Charmed", dispel_rows[0].detail)

    def test_capability_grant_is_inert_payload(self) -> None:
        technique = self._technique(intensity=3)
        TechniqueCapabilityGrantFactory(technique=technique)
        context = EvalContext()
        reference = ReferenceFrame(outgoing_dpr=1.0, incoming_dpr=1.0, source_label="test")

        report = evaluate_technique(technique, context, reference)

        capability_rows = [v for v in report.valuations if v.kind == _KIND_CAPABILITY]
        self.assertEqual(len(capability_rows), 1)
        self.assertEqual(capability_rows[0].value, 0.0)
        self.assertEqual(capability_rows[0].provenance, ValuationProvenance.INERT_PAYLOAD)


class TreatmentHealingTests(TechniquePowerEvalValuatorTestCase):
    """4: treatment healing, capped at reference.incoming_dpr."""

    def test_treatment_healing_is_capped_at_incoming_dpr(self) -> None:
        technique = self._technique(intensity=5)
        treatment_template = TreatmentTemplateFactory(
            mend_on_crit=10, mend_on_success=6, mend_on_partial=2
        )
        TechniqueTreatment.objects.create(
            technique=technique,
            treatment_template=treatment_template,
            target_kind=ConditionTargetKind.ALLY,
            minimum_success_level=1,
        )
        context = EvalContext()
        reference = ReferenceFrame(outgoing_dpr=0.0, incoming_dpr=5.0, source_label="test")

        report = evaluate_technique(technique, context, reference)

        # Uncapped E[heal] is far above 5 (see the next test), so it is capped at
        # reference.incoming_dpr = 5.0.
        heal_rows = [v for v in report.valuations if v.kind == _KIND_HEAL]
        self.assertEqual(len(heal_rows), 1)
        self.assertEqual(heal_rows[0].value, 5.0)
        self.assertEqual(heal_rows[0].provenance, ValuationProvenance.FORMULA)

    def test_treatment_healing_uncapped_below_incoming_dpr(self) -> None:
        technique = self._technique(intensity=5)
        treatment_template = TreatmentTemplateFactory(
            mend_on_crit=10, mend_on_success=6, mend_on_partial=2
        )
        TechniqueTreatment.objects.create(
            technique=technique,
            treatment_template=treatment_template,
            target_kind=ConditionTargetKind.ALLY,
            minimum_success_level=1,
        )
        context = EvalContext()
        reference = ReferenceFrame(outgoing_dpr=0.0, incoming_dpr=10_000.0, source_label="test")

        report = evaluate_technique(technique, context, reference)

        heal_rows = [v for v in report.valuations if v.kind == _KIND_HEAL]
        self.assertEqual(len(heal_rows), 1)
        # A heal rides the cast roll (#5424): the caster's level 10 plus the share an impact
        # grade adds (0.3 at SL 1, 1.0 at SL 3), read in the seeded healing range, which copies
        # the damage range. SL 1 at level 10.3 is (443, 662), middle 552.5; SL 3 at level 11.0
        # is (577, 864), middle 720.5; 50% each. The treatment's own mend amounts are not read.
        self.assertAlmostEqual(heal_rows[0].value, 0.5 * 552.5 + 0.5 * 720.5, places=6)


class MoraleValuationTests(TechniquePowerEvalValuatorTestCase):
    """ESTIMATE: the share of one break, priced as that share of incoming_dpr (#4619)."""

    def _bands(self) -> list[_MatchupBand]:
        return [
            _MatchupBand(success_level=1, probability=0.5),
            _MatchupBand(success_level=2, probability=0.5),
        ]

    def _reference(self) -> ReferenceFrame:
        return ReferenceFrame(outgoing_dpr=9.0, incoming_dpr=9.0, source_label="t")

    def _valuation(self, **row):
        technique = self._technique()
        TechniqueMoraleEffectFactory(technique=technique, **row)
        return _morale_valuation(
            technique, power=5, bands=self._bands(), reference=self._reference()
        )

    def test_prices_the_share_of_one_break(self) -> None:
        v = self._valuation(base_morale=30, morale_per_extra_sl=10)
        # 0.5 * 30 + 0.5 * 40 = 35 of the 45 to break.
        self.assertEqual(v.kind, "control")
        self.assertEqual(v.provenance, ValuationProvenance.ESTIMATE)
        self.assertAlmostEqual(v.value, 35 / 45 * 9.0)

    def test_caps_at_one_break(self) -> None:
        v = self._valuation(base_morale=90)
        self.assertAlmostEqual(v.value, 9.0)

    def test_skips_bands_below_the_minimum(self) -> None:
        v = self._valuation(base_morale=30, morale_per_extra_sl=10, minimum_success_level=2)
        # per-extra-SL counts from the minimum, so the SL2 band is 30, not 40: 0.5 * 30.
        self.assertAlmostEqual(v.value, 15 / 45 * 9.0)

    def test_no_morale_row_no_valuation(self) -> None:
        technique = self._technique()
        self.assertIsNone(
            _morale_valuation(technique, power=5, bands=self._bands(), reference=self._reference())
        )

    def test_evaluate_technique_includes_the_morale_row(self) -> None:
        technique = self._technique()
        TechniqueMoraleEffectFactory(technique=technique, base_morale=30)
        report = evaluate_technique(technique, EvalContext(), self._reference())
        self.assertEqual(len([v for v in report.valuations if v.label == "morale"]), 1)


class LanguageEffectExclusionTests(TechniquePowerEvalValuatorTestCase):
    """Decision 10 (#4090): a fluency bonus is not priced as a combat roll bonus."""

    def _language_target(self):
        trait = TraitFactory(name="PricingTongue", trait_type=TraitType.LANGUAGE)
        return ModifierTargetFactory(
            name="PricingTongue",
            category=ModifierCategoryFactory(name="language"),
            target_trait=trait,
        )

    def test_language_only_technique_reports_not_combat_power(self) -> None:
        technique = self._technique()
        condition = ConditionTemplateFactory(default_duration_value=3)
        ConditionModifierEffectFactory(
            condition=condition,
            modifier_target=self._language_target(),
            value=20,
            scales_with_severity=True,
        )
        TechniqueAppliedConditionFactory(
            technique=technique, condition=condition, target_kind=ConditionTargetKind.SELF
        )
        reference = ReferenceFrame(outgoing_dpr=20.0, incoming_dpr=15.0, source_label="test")

        report = evaluate_technique(technique, EvalContext(level=10), reference)

        self.assertEqual(report.baseline_de, 0.0)
        self.assertIn(FLAG_NOT_COMBAT_POWER, report.flags)
        provenances = [v.provenance for v in report.valuations]
        self.assertIn(ValuationProvenance.NOT_COMBAT_POWER, provenances)
        self.assertNotIn(ValuationProvenance.UNPRICEABLE, provenances)

    def test_stat_buff_price_is_unchanged_by_an_added_language_row(self) -> None:
        stat_target = ModifierTargetFactory(name="PricingStatTarget")
        reference = ReferenceFrame(outgoing_dpr=20.0, incoming_dpr=15.0, source_label="test")

        plain = self._technique()
        plain_condition = ConditionTemplateFactory(default_duration_value=3)
        ConditionModifierEffectFactory(
            condition=plain_condition, modifier_target=stat_target, value=10
        )
        TechniqueAppliedConditionFactory(
            technique=plain, condition=plain_condition, target_kind=ConditionTargetKind.SELF
        )

        mixed = self._technique()
        mixed_condition = ConditionTemplateFactory(default_duration_value=3)
        ConditionModifierEffectFactory(
            condition=mixed_condition, modifier_target=stat_target, value=10
        )
        ConditionModifierEffectFactory(
            condition=mixed_condition, modifier_target=self._language_target(), value=40
        )
        TechniqueAppliedConditionFactory(
            technique=mixed, condition=mixed_condition, target_kind=ConditionTargetKind.SELF
        )

        plain_report = evaluate_technique(plain, EvalContext(level=10), reference)
        mixed_report = evaluate_technique(mixed, EvalContext(level=10), reference)

        self.assertAlmostEqual(plain_report.baseline_de, mixed_report.baseline_de, places=6)
        self.assertNotIn(FLAG_NOT_COMBAT_POWER, plain_report.flags)
        self.assertIn(FLAG_NOT_COMBAT_POWER, mixed_report.flags)

    def test_batched_language_lookup_does_not_scale_queries_with_condition_count(self) -> None:
        """#4090 review fix: ``has_language_modifier_effects`` used to run one query per
        applied-condition row inside ``_condition_application_valuations`` (which itself
        runs twice per technique -- baseline + amplified power -- so N rows cost 2N
        queries). ``de_valuation.condition_ids_with_language_effects`` is the batched
        replacement: one query covering any number of condition ids. This test isolates
        that specific function's query count rather than wrapping the whole
        ``evaluate_technique`` pipeline, because ``_routed_condition_valuation`` has its
        own, pre-existing, out-of-scope per-row queries (team-lane + generic-modifier
        checks) that already scale with row count for reasons unrelated to this fix --
        asserting a flat total query count across the whole pipeline would conflate the
        two and either fail for the wrong reason or hide a regression in the right one.
        """
        from world.magic.services import de_valuation

        one_condition_id = [ConditionTemplateFactory().pk]
        three_condition_ids = [ConditionTemplateFactory().pk for _ in range(3)]

        with self.assertNumQueries(1):
            de_valuation.condition_ids_with_language_effects(one_condition_id)

        with self.assertNumQueries(1):
            de_valuation.condition_ids_with_language_effects(three_condition_ids)
