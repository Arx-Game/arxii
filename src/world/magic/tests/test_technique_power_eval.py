"""Tests for the technique combat-power evaluator (#3279 Task 1).

Covers the damage payload valuator, the baseline-vs-amplified power comparison
(via the pure helpers extracted from ``power_terms.py`` in this same task),
windup division, the ``weapon_scaled`` flag, effective-anima-cost-driven
``de_per_anima``, and a regression guard on the extracted pure helpers
themselves. Buffs/debuffs/control/mitigation/heals/dispel/capability payloads
are Task 2's scope — not covered here.
"""

from __future__ import annotations

from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from world.conditions.factories import (
    ConditionDamageOverTimeFactory,
    ConditionTemplateFactory,
)
from world.covenants.added_effects import payload_prefetches
from world.covenants.factories import (
    CovenantRoleFactory,
    VowAddedEffectAppliedConditionFactory,
    VowAddedEffectDamageProfileFactory,
    VowAddedEffectFactory,
)
from world.covenants.models import VowAddedEffect
from world.magic.factories import TechniqueDamageProfileFactory, TechniqueFactory
from world.magic.models.techniques import ConditionTargetKind
from world.magic.services.power_terms import (
    blend_power_contribution,
    get_covenant_role_blend_config,
    specialty_power_contribution,
)
from world.magic.services.technique_power_eval import evaluate_technique, provenance_split
from world.magic.services.techniques import calculate_effective_anima_cost
from world.magic.services.threads import vow_thread_width
from world.magic.types.technique_power import (
    EvalContext,
    PayloadValuation,
    ReferenceFrame,
    ValuationProvenance,
)
from world.seeds.modifier_values import seed_modifier_value_tables
from world.traits.factories import (
    CheckOutcomeFactory,
    CheckRankFactory,
    ResultChartFactory,
    ResultChartOutcomeFactory,
)
from world.traits.models import ResultChart

_PLACEHOLDER_REFERENCE = ReferenceFrame(outgoing_dpr=0.0, incoming_dpr=0.0, source_label="test")

#: The seeded damage range at levels 10 to 13, written out by hand from the placeholder
#: ladder (levels 1 to 8 are the spec table, each later level one and a half times the one
#: before, rounded half up). The evaluator reads the middle of the range at a fractional level.
_RANGE_AT_LEVEL = {10: (385, 576), 11: (577, 864), 12: (866, 1296), 13: (1299, 1944)}


def _range_middle(level: Decimal) -> float:
    """The middle of the seeded damage range at ``level`` between the whole levels 10 and 13.

    Each end is the lower level's value plus the fraction of the step to the next level, rounded
    half up as the lane read rounds it.
    """
    whole = int(level)
    fraction = level - whole
    ends = []
    for end in (0, 1):
        low = Decimal(_RANGE_AT_LEVEL[whole][end])
        step = Decimal(_RANGE_AT_LEVEL[whole + 1][end]) - low
        ends.append(int((low + fraction * step).quantize(Decimal(1), rounding="ROUND_HALF_UP")))
    return sum(ends) / 2


def _expected_damage_de(extra_levels: Decimal = Decimal(0)) -> float:
    """E[DE] of one Large damage row: the default caster is level 10, the technique's Large
    adds half a level (the check lane's level widths are equal), the Success band (SL 1) adds the
    seeded 0.3 of a level and the critical band (SL 3 reads the SL 2 row) adds 1.0. The two
    bands are 50% each."""
    base = Decimal(10) + Decimal("0.5") + extra_levels
    return 0.5 * _range_middle(base + Decimal("0.3")) + 0.5 * _range_middle(base + Decimal(1))


class TechniquePowerEvalDamageTests(TestCase):
    """Damage valuator + power/anima plumbing (#3279 Task 1)."""

    @classmethod
    def setUpTestData(cls) -> None:
        # A single CheckRank at rank=0/min_points=0 puts EvalContext's default
        # roller_points=25 and target_difficulty=25 at the same rank, so the
        # derived rank_difference is 0 — matching the chart below.
        CheckRankFactory(rank=0, min_points=0)

        # Two-band, even-split chart at rank_difference=0 (mirrors
        # web/admin/tests/test_checks_analytics.py's setup pattern): SL 1 on
        # rolls 1-50, SL 3 on rolls 51-100 -> P=0.5 each.
        cls.sl1 = CheckOutcomeFactory(name="Partial", success_level=1)
        cls.sl3 = CheckOutcomeFactory(name="Full", success_level=3)
        chart = ResultChartFactory(rank_difference=0, name="Even")
        ResultChartOutcomeFactory(chart=chart, outcome=cls.sl1, min_roll=1, max_roll=50)
        ResultChartOutcomeFactory(chart=chart, outcome=cls.sl3, min_roll=51, max_roll=100)

        # The seeded level tables carry the damage range and the impact grade shares.
        seed_modifier_value_tables()

    def setUp(self) -> None:
        # ResultChart._chart_cache is a process-level dict, not
        # transaction-scoped — clear it so this class's own chart wins.
        ResultChart.clear_cache()

    def _technique(self, **kwargs):
        kwargs.setdefault("intensity", 4)
        kwargs.setdefault("damage_profile", False)
        return TechniqueFactory(**kwargs)

    def test_one_damage_profile_matches_hand_computed_expectation(self) -> None:
        """The row's Large size and each band's impact grade set the level it is read at."""
        technique = self._technique(intensity=4)
        TechniqueDamageProfileFactory(
            technique=technique,
            minimum_success_level=1,
        )

        report = evaluate_technique(technique, EvalContext(), _PLACEHOLDER_REFERENCE)

        expected_de = _expected_damage_de()

        self.assertEqual(report.baseline_power, 4)
        self.assertAlmostEqual(report.baseline_de, expected_de, places=9)
        self.assertEqual(len(report.valuations), 1)
        self.assertEqual(report.valuations[0].kind, "damage")
        self.assertAlmostEqual(report.formula_baseline_de, report.baseline_de)
        self.assertEqual(report.estimated_baseline_de, 0.0)

    def test_amplified_power_matches_role_band_pure_helpers(self) -> None:
        """amplified_power - baseline_power == int(blend) + int(specialty) at one level's
        width at the rung of a vow thread stored at thread_level (#5093)."""
        technique = self._technique(intensity=4)
        TechniqueDamageProfileFactory(technique=technique, minimum_success_level=1)
        # The seeded CHECK baseline rows make a width: rungs 11 and 12, 8 points apart.
        context = EvalContext(thread_level=110)

        report = evaluate_technique(technique, context, _PLACEHOLDER_REFERENCE)

        config = get_covenant_role_blend_config()
        width = vow_thread_width(context.thread_level)
        self.assertEqual(width, 8)
        expected_blend = int(blend_power_contribution(width, Decimal(1), config.multiplier_tenths))
        expected_specialty = int(specialty_power_contribution(width, 10))

        self.assertEqual(
            report.amplified_power - report.baseline_power,
            expected_blend + expected_specialty,
        )

    def test_windup_divides_de_and_weapon_scaled_flag_set(self) -> None:
        technique = self._technique(intensity=4, windup_rounds=2)
        TechniqueDamageProfileFactory(
            technique=technique,
            minimum_success_level=1,
            uses_equipped_weapon=True,
        )

        report = evaluate_technique(technique, EvalContext(), _PLACEHOLDER_REFERENCE)

        expected_de = _expected_damage_de() / 3  # divided by (1 + windup_rounds)

        self.assertAlmostEqual(report.baseline_de, expected_de, places=9)
        self.assertIn("windup:2", report.flags)
        self.assertIn("weapon_scaled", report.flags)

    def test_de_per_anima_uses_effective_control_delta_cost(self) -> None:
        technique = self._technique(intensity=4, control=6, anima_cost=10)
        TechniqueDamageProfileFactory(technique=technique, minimum_success_level=1)

        report = evaluate_technique(technique, EvalContext(), _PLACEHOLDER_REFERENCE)

        effective = calculate_effective_anima_cost(
            base_cost=10,
            intensity_level=4,
            control_level=6,
            current_anima=1_000_000,
            lethal=True,
        )

        self.assertEqual(report.effective_anima, effective.effective_cost)
        self.assertAlmostEqual(
            report.de_per_anima,
            report.baseline_de / max(1, effective.effective_cost),
            places=9,
        )


class PowerTermPureHelperExtractionTests(TestCase):
    """Regression guard: extracted helpers reproduce the pre-refactor inline arithmetic (#3279)."""

    def test_blend_power_contribution_matches_inline_formula(self) -> None:
        level_width, blend_weight, multiplier_tenths = 7, Decimal("0.5"), 20
        expected = Decimal(level_width) * blend_weight * multiplier_tenths / 10
        self.assertEqual(
            blend_power_contribution(level_width, blend_weight, multiplier_tenths), expected
        )

    def test_blend_power_contribution_second_sample(self) -> None:
        level_width, blend_weight, multiplier_tenths = 12, Decimal(1), 15
        expected = Decimal(level_width) * blend_weight * multiplier_tenths / 10
        self.assertEqual(
            blend_power_contribution(level_width, blend_weight, multiplier_tenths), expected
        )

    def test_specialty_power_contribution_matches_inline_formula(self) -> None:
        level_width, multiplier_tenths = 7, 15
        expected = Decimal(level_width) * multiplier_tenths / 10
        self.assertEqual(specialty_power_contribution(level_width, multiplier_tenths), expected)

    def test_specialty_power_contribution_second_sample(self) -> None:
        level_width, multiplier_tenths = 20, 10
        expected = Decimal(level_width) * multiplier_tenths / 10
        self.assertEqual(specialty_power_contribution(level_width, multiplier_tenths), expected)


class ProvenanceSplitTests(TestCase):
    """formula/parsed and estimate totals are kept apart; zero buckets count for neither."""

    def _valuation(self, value: float, provenance: ValuationProvenance) -> PayloadValuation:
        return PayloadValuation(
            kind="damage", label="x", value=value, provenance=provenance, detail=""
        )

    def test_splits_formula_parsed_from_estimate(self) -> None:
        formula, estimate = provenance_split(
            [
                self._valuation(4.0, ValuationProvenance.FORMULA),
                self._valuation(2.5, ValuationProvenance.PARSED),
                self._valuation(3.0, ValuationProvenance.ESTIMATE),
                self._valuation(0.0, ValuationProvenance.UNPRICEABLE),
            ]
        )
        self.assertAlmostEqual(formula, 6.5)
        self.assertAlmostEqual(estimate, 3.0)

    def test_empty_valuations_split_to_zero(self) -> None:
        self.assertEqual(provenance_split([]), (0.0, 0.0))


class VowEffectTermTests(TestCase):
    """The vow term (#4930): what a vow's added effects add to a technique's DE."""

    @classmethod
    def setUpTestData(cls) -> None:
        # The same even two-band chart as TechniquePowerEvalDamageTests: SL 1 and SL 3,
        # P=0.5 each, with the seeded level tables.
        seed_modifier_value_tables()
        CheckRankFactory(rank=0, min_points=0)
        sl1 = CheckOutcomeFactory(name="Partial", success_level=1)
        sl3 = CheckOutcomeFactory(name="Full", success_level=3)
        chart = ResultChartFactory(rank_difference=0, name="Even")
        ResultChartOutcomeFactory(chart=chart, outcome=sl1, min_roll=1, max_roll=50)
        ResultChartOutcomeFactory(chart=chart, outcome=sl3, min_roll=51, max_roll=100)

        cls.technique = TechniqueFactory(intensity=4, damage_profile=False, windup_rounds=1)
        TechniqueDamageProfileFactory(
            technique=cls.technique,
            minimum_success_level=1,
        )
        cls.role = CovenantRoleFactory()

    def setUp(self) -> None:
        ResultChart.clear_cache()

    def _damage_effect(self, *, unlock: int = 0, per_level: int = 0) -> VowAddedEffect:
        """A vow row with one damage profile sized like the technique's own."""
        effect = VowAddedEffectFactory(
            covenant_role=self.role,
            unlock_thread_level=unlock,
            damage_tenths=per_level,
        )
        VowAddedEffectDamageProfileFactory(
            effect=effect,
            minimum_success_level=1,
        )
        return self._fetched([effect])[0]

    def _fetched(self, effects: list[VowAddedEffect]) -> list[VowAddedEffect]:
        """The rows as a reader fetches them: the four payload prefetches."""
        return list(
            VowAddedEffect.objects.filter(pk__in=[e.pk for e in effects])
            .order_by("unlock_thread_level")
            .prefetch_related(*payload_prefetches())
        )

    def _report(self, effects: list[VowAddedEffect], level: int = 0):
        return evaluate_technique(
            self.technique,
            EvalContext(),
            _PLACEHOLDER_REFERENCE,
            vow_effects=effects,
            vow_thread_level=level,
        )

    def test_no_vow_effects_leaves_the_report_unchanged(self) -> None:
        own = evaluate_technique(self.technique, EvalContext(), _PLACEHOLDER_REFERENCE)
        self.assertEqual(self._report([]), own)
        # The technique's own figures, by hand: its one row's DE over (1 + windup 1).
        self.assertAlmostEqual(own.baseline_de, _expected_damage_de() / 2)
        self.assertEqual([v.kind for v in own.valuations], ["damage"])
        empty = VowAddedEffectFactory(covenant_role=self.role, unlock_thread_level=70)
        self.assertEqual(self._report(self._fetched([empty]), level=9), own)

    def test_a_vow_damage_row_adds_its_de_and_changes_no_cost(self) -> None:
        own = evaluate_technique(self.technique, EvalContext(), _PLACEHOLDER_REFERENCE)
        report = self._report([self._damage_effect()])
        self.assertAlmostEqual(report.baseline_de, (_expected_damage_de() * 2) / 2)
        self.assertEqual([v.kind for v in report.valuations], ["damage", "vow damage"])
        self.assertEqual(report.valuations[1].label, "untyped damage")
        self.assertGreater(report.amplified_de, own.amplified_de)
        for field in ("baseline_power", "amplified_power", "effective_anima", "flags"):
            with self.subTest(field=field):
                self.assertEqual(getattr(report, field), getattr(own, field))

    def test_the_level_bonus_raises_each_band_level(self) -> None:
        # Thread level 20 is 2 rungs above unlock 0, x 3 per rung = +6 points per band. A level
        # is 8 check points wide at the default caster's level, so the points are 0.75 of a level.
        report = self._report([self._damage_effect(per_level=3)], level=20)
        self.assertAlmostEqual(
            report.valuations[1].value, _expected_damage_de(extra_levels=Decimal("0.75"))
        )

    def test_an_effect_below_its_unlock_is_priced_with_no_bonus(self) -> None:
        report = self._report([self._damage_effect(unlock=50, per_level=3)], level=20)
        self.assertAlmostEqual(report.valuations[1].value, _expected_damage_de())

    def test_an_upgrade_replaces_its_base(self) -> None:
        base = self._damage_effect()
        upgrade = VowAddedEffectFactory(
            covenant_role=self.role, unlock_thread_level=10, upgrades=base
        )
        report = self._report(self._fetched([base, upgrade]))
        self.assertEqual([v.kind for v in report.valuations], ["damage"])

    def test_an_applied_condition_is_valued_with_its_bonuses(self) -> None:
        condition = ConditionTemplateFactory()
        ConditionDamageOverTimeFactory(
            condition=condition, base_damage=5, scales_with_severity=True
        )
        effect = VowAddedEffectFactory(
            covenant_role=self.role,
            unlock_thread_level=0,
            severity_tenths=2,
            duration_tenths=1,
        )
        VowAddedEffectAppliedConditionFactory(
            effect=effect,
            condition=condition,
            target_kind=ConditionTargetKind.ENEMY,
            base_severity=1,
            base_duration_rounds=2,
        )
        [fetched] = self._fetched([effect])
        with self.subTest(level=0):
            # Severity 1 x 5 damage a round x 2 rounds.
            [line] = [v for v in self._report([fetched]).valuations if v.kind == "vow debuff"]
            self.assertAlmostEqual(line.value, 10.0)
        with self.subTest(level=30):
            # Thread level 30 is 3 rungs: severity 1 + 6 = 7, so 35 a round, over 2 + 3 = 5 rounds.
            [line] = [
                v for v in self._report([fetched], level=30).valuations if v.kind == "vow debuff"
            ]
            self.assertAlmostEqual(line.value, 175.0)

    def test_queries_do_not_grow_with_prefetched_damage_effects(self) -> None:
        one = [self._damage_effect()]
        two = self._fetched([one[0], self._damage_effect(unlock=40)])
        self._report(one)  # warm the technique's own cached payload lists
        with CaptureQueriesContext(connection) as one_effect:
            self._report(one)
        with CaptureQueriesContext(connection) as two_effects:
            self._report(two)
        self.assertEqual(len(two_effects), len(one_effect))
