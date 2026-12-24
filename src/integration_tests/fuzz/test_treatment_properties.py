"""Fuzz: what a treatment does, and what it is refused for.

From ``perform_treatment`` and its helpers: the outcome tier picks the authored amount
(critical, success, partial, failure); severity stops at 0, where the condition is resolved;
a failure lays the authored backlash on the helper and mends nothing. A mend adds
``mend_intensity_multiplier`` times the caster's power, and ``mend_wound`` keeps it under
"cap_fraction x wound.damage_taken" (0.75 when none is named, ADR-0156) and under
``max_health``. On a pending mage scar the amount is tiers, and a scar treated to nothing is
resolved with no alteration made.

The gates are the "full preflight gate suite" of the same docstring, each with its own
exception, and all of them run before the roll. ``docs/systems/conditions.md``, "Costs": "a
helper short of resonance is refused".
"""

from __future__ import annotations

from collections.abc import Callable
from fractions import Fraction

from django.utils import timezone
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.test_helpers import force_check_outcome, make_player_character
from world.conditions.constants import TreatmentTargetKind
from world.conditions.exceptions import (
    HelperEngagedForTreatment,
    NoSupportingBondThread,
    TreatmentAlreadyAttempted,
    TreatmentParentMismatch,
    TreatmentResonanceInsufficient,
    TreatmentScenePrerequisiteFailed,
    TreatmentTargetMismatch,
)
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionTemplateFactory,
    TreatmentTemplateFactory,
)
from world.conditions.models import ConditionInstance, TreatmentAttempt, TreatmentTemplate
from world.conditions.services import has_condition, perform_treatment
from world.conditions.test_helpers import forget_rolled_back_rows
from world.magic.constants import PendingAlterationStatus, TargetKind
from world.magic.factories import (
    CharacterResonanceFactory,
    PendingAlterationFactory,
    ResonanceFactory,
    ThreadFactory,
)
from world.magic.models import CharacterResonance, MagicalAlterationEvent, PendingAlteration
from world.mechanics.factories import CharacterEngagementFactory
from world.relationships.factories import CharacterRelationshipFactory
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.scenes.models import Scene
from world.traits.factories import CheckOutcomeFactory
from world.vitals.constants import WoundKind
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.models import CharacterVitals, Wound

#: Each example builds its own people and rows, so half the usual number are drawn; the
#: written examples pin the boundaries.
FEWER = settings(max_examples=25)

TIERS = {2: "crit", 1: "success", 0: "partial", -1: "failure", -2: "failure"}
levels = st.sampled_from(sorted(TIERS))
#: What a treatment authors for a critical, a success and a partial.
amounts = st.tuples(st.integers(1, 9), st.integers(1, 9), st.integers(1, 9))


def _authored(tier: str, amounts: tuple[int, int, int]) -> int:
    """The amount for ``tier``: a failure's is authored 0 here, and a mend has none at all."""
    return dict(zip(("crit", "success", "partial"), amounts, strict=True)).get(tier, 0)


def _reductions(amounts: tuple[int, int, int]) -> dict[str, int]:
    crit, success, partial = amounts
    return {
        "reduction_on_crit": crit,
        "reduction_on_success": success,
        "reduction_on_partial": partial,
        "reduction_on_failure": 0,
    }


class WhatATreatmentDoes(HypothesisTestCase):
    def _treat(
        self,
        level: int,
        treatment: TreatmentTemplate,
        patient: CharacterSheet,
        effect: object,
        **extra: object,
    ) -> tuple[CharacterSheet, object]:
        helper = CharacterSheetFactory()
        outcome = CheckOutcomeFactory(name=f"<at {level}>", success_level=level)
        with force_check_outcome(outcome):
            result = perform_treatment(
                helper_sheet=helper,
                target_sheet=patient,
                scene=SceneFactory(is_active=True),
                treatment=treatment,
                target_effect=effect,
                **extra,
            )
        self.assertEqual(result.attempt.outcome, outcome)
        return helper, result

    @FEWER
    @given(
        level=levels,
        amounts=amounts,
        severity=st.integers(1, 12),
        aftermath=st.booleans(),
        backlash=st.integers(0, 3),
    )
    @example(level=1, amounts=(5, 3, 1), severity=10, aftermath=True, backlash=0)
    @example(level=0, amounts=(5, 3, 1), severity=10, aftermath=True, backlash=0)
    @example(level=2, amounts=(5, 3, 1), severity=5, aftermath=True, backlash=0)
    @example(level=-1, amounts=(5, 3, 1), severity=10, aftermath=True, backlash=2)
    def test_the_roll_picks_the_easing_and_a_failure_costs_the_helper(
        self,
        level: int,
        amounts: tuple[int, int, int],
        severity: int,
        aftermath: bool,
        backlash: int,
    ) -> None:
        forget_rolled_back_rows()
        soulfray = ConditionTemplateFactory()
        carried = ConditionTemplateFactory(parent_condition=soulfray) if aftermath else soulfray
        patient = CharacterSheetFactory()
        effect = ConditionInstanceFactory(
            target=patient.character, condition=carried, severity=severity
        )
        treatment = TreatmentTemplateFactory(
            target_kind=(
                TreatmentTargetKind.AFTERMATH if aftermath else TreatmentTargetKind.PRIMARY
            ),
            target_condition=soulfray,
            scene_required=False,
            backlash_severity_on_failure=backlash,
            backlash_target_condition=soulfray,
            **_reductions(amounts),
        )

        helper, result = self._treat(level, treatment, patient, effect)

        eased = _authored(TIERS[level], amounts)
        left = max(0, severity - eased)
        row = ConditionInstance.objects.filter(pk=effect.pk).values("severity", "resolved_at")[0]
        self.assertEqual((row["severity"], row["resolved_at"] is None), (left, left > 0))
        self.assertEqual(result.target_resolved, left == 0)
        self.assertEqual(result.effect_applied, level >= 0)
        strain = backlash if level < 0 else 0
        hers = ConditionInstance.objects.filter(target=helper.character, condition=soulfray)
        self.assertEqual(list(hers.values_list("severity", flat=True)), [strain] if strain else [])
        # The record the scene's treatment history reads.
        kept = TreatmentAttempt.objects.get(pk=result.attempt.pk)
        self.assertEqual((kept.helper_id, kept.target_id), (helper.pk, patient.pk))
        self.assertEqual((kept.treatment, kept.target_condition_instance), (treatment, effect))
        self.assertEqual((kept.severity_reduced, kept.helper_backlash_applied), (eased, strain))
        self.assertEqual((kept.resonance_spent, kept.anima_spent), (0, 0))

    @FEWER
    @given(
        level=levels,
        mends=st.tuples(st.integers(1, 60), st.integers(1, 60), st.integers(1, 60)),
        damage=st.integers(1, 120),
        health=st.integers(1, 99),
        multiplier=st.integers(0, 3),
        power=st.integers(0, 40),
    )
    @example(level=1, mends=(20, 10, 5), damage=40, health=20, multiplier=0, power=100)
    @example(level=2, mends=(100, 10, 5), damage=40, health=20, multiplier=0, power=0)
    @example(level=1, mends=(20, 10, 5), damage=40, health=20, multiplier=2, power=5)
    @example(level=1, mends=(20, 10, 5), damage=40, health=20, multiplier=5, power=1000)
    @example(level=-1, mends=(20, 10, 5), damage=40, health=20, multiplier=5, power=1000)
    @example(level=2, mends=(20, 10, 5), damage=1000, health=99, multiplier=0, power=0)
    def test_a_mend_stops_short_of_the_whole_wound(  # noqa: PLR0913 - one per input
        self,
        level: int,
        mends: tuple[int, int, int],
        damage: int,
        health: int,
        multiplier: int,
        power: int,
    ) -> None:
        forget_rolled_back_rows()
        CharacterVitals.flush_instance_cache(force=True)
        gash = ConditionTemplateFactory()
        patient = CharacterSheetFactory()
        CharacterVitalsFactory(character_sheet=patient, health=health, max_health=100)
        effect = ConditionInstanceFactory(target=patient.character, condition=gash, severity=9)
        wound = Wound.objects.create(
            character_sheet=patient,
            kind=WoundKind.MAJOR,
            condition_instance=effect,
            damage_taken=damage,
        )
        crit, success, partial = mends
        treatment = TreatmentTemplateFactory(
            target_kind=TreatmentTargetKind.PRIMARY,
            target_condition=gash,
            scene_required=False,
            once_per_scene_per_helper=False,
            once_per_wound_per_helper=True,
            mend_on_crit=crit,
            mend_on_success=success,
            mend_on_partial=partial,
            mend_intensity_multiplier=multiplier,
        )

        _helper, result = self._treat(level, treatment, patient, effect, power_intensity=power)

        offered = _authored(TIERS[level], mends)
        if offered:
            offered += multiplier * power
        mended = min(offered, int(Fraction(3, 4) * damage), 100 - health)
        self.assertEqual((result.health_mended, result.attempt.health_mended), (mended, mended))
        self.assertEqual(Wound.objects.get(pk=wound.pk).health_mended_total, mended)
        now = CharacterVitals.objects.filter(character_sheet=patient)
        self.assertEqual(now.values_list("health", flat=True)[0], health + mended)

    @FEWER
    @given(level=levels, amounts=amounts, tier=st.integers(1, 5))
    @example(level=1, amounts=(2, 1, 1), tier=3)
    @example(level=1, amounts=(2, 1, 1), tier=1)
    @example(level=-1, amounts=(2, 1, 1), tier=2)
    def test_a_mage_scar_loses_tiers_and_one_treated_away_is_never_made(
        self, level: int, amounts: tuple[int, int, int], tier: int
    ) -> None:
        forget_rolled_back_rows()
        PendingAlteration.flush_instance_cache(force=True)
        patient = CharacterSheetFactory()
        pending = PendingAlterationFactory(tier=tier, character=patient)
        treatment = TreatmentTemplateFactory(
            target_kind=TreatmentTargetKind.PENDING_ALTERATION,
            scene_required=False,
            backlash_severity_on_failure=1,
            backlash_target_condition=(soulfray := ConditionTemplateFactory()),
            **_reductions(amounts),
        )

        helper, result = self._treat(level, treatment, patient, pending)

        left = max(0, tier - _authored(TIERS[level], amounts))
        self.assertEqual((result.tiers_reduced, result.target_resolved), (tier - left, left == 0))
        row = PendingAlteration.objects.filter(pk=pending.pk).values()[0]
        if left:
            self.assertEqual((row["tier"], row["status"]), (left, PendingAlterationStatus.OPEN))
        else:
            self.assertEqual(row["status"], PendingAlterationStatus.RESOLVED)
            self.assertIsNone(row["resolved_alteration_id"])
        self.assertFalse(MagicalAlterationEvent.objects.exists())
        self.assertEqual(has_condition(helper.character, soulfray), level < 0)


class Tending:
    """A helper, a patient and a scene in which the treatment may be tried."""

    def __init__(self) -> None:
        self.helper = make_player_character(CharacterSheetFactory())
        self.patient = make_player_character(CharacterSheetFactory())
        self.scene: Scene = SceneFactory(is_active=True)
        for sheet in (self.helper, self.patient):
            tenure = sheet.roster_entry.tenures.get()
            SceneParticipationFactory(scene=self.scene, account=tenure.player_data.account)
        self.soulfray = ConditionTemplateFactory()
        self.effect: object = self.lasting(self.soulfray)
        self.resonance = ResonanceFactory()
        self.balance = CharacterResonanceFactory(
            character_sheet=self.helper, resonance=self.resonance, balance=10, lifetime_earned=10
        )
        self.bond = self.thread(self.patient)
        self.treatment = TreatmentTemplateFactory(
            target_kind=TreatmentTargetKind.AFTERMATH,
            target_condition=self.soulfray,
            requires_bond=True,
            resonance_cost=3,
        )

    def lasting(self, parent: object) -> ConditionInstance:
        """An aftermath of ``parent`` on the patient."""
        return ConditionInstanceFactory(
            target=self.patient.character,
            condition=ConditionTemplateFactory(parent_condition=parent),
            severity=10,
        )

    def thread(self, toward: CharacterSheet) -> object:
        """The helper's thread on their tie to ``toward``."""
        return ThreadFactory(
            owner=self.helper,
            resonance=self.resonance,
            target_kind=TargetKind.RELATIONSHIP_TRACK,
            target_trait=None,
            target_relationship=CharacterRelationshipFactory(source=self.helper, target=toward),
        )

    def attempt(self, **extra: object) -> object:
        return perform_treatment(
            helper_sheet=self.helper,
            target_sheet=self.patient,
            scene=self.scene,
            treatment=self.treatment,
            target_effect=self.effect,
            bond_thread=self.bond,
            **extra,
        )


def _wrong_kind(kind: str) -> Callable[[Tending], None]:
    def spoil(tending: Tending) -> None:
        tending.treatment.target_kind = kind
        if kind != TreatmentTargetKind.PENDING_ALTERATION:
            tending.effect = PendingAlterationFactory(character=tending.patient)

    return spoil


def _another_conditions_aftermath(tending: Tending) -> None:
    tending.effect = tending.lasting(ConditionTemplateFactory())


def _another_condition(tending: Tending) -> None:
    tending.treatment.target_kind = TreatmentTargetKind.PRIMARY


def _no_bond(tending: Tending) -> None:
    tending.bond = None


def _somebody_elses_bond(tending: Tending) -> None:
    tending.bond.owner = CharacterSheetFactory()
    tending.bond.save(update_fields=["owner"])


def _a_bond_to_another(tending: Tending) -> None:
    tending.bond = tending.thread(CharacterSheetFactory())


def _a_retired_bond(tending: Tending) -> None:
    tending.bond.retired_at = timezone.now()
    tending.bond.save(update_fields=["retired_at"])


def _the_scene_is_over(tending: Tending) -> None:
    tending.scene.is_active = False
    tending.scene.save(update_fields=["is_active"])


def _absent(who: str) -> Callable[[Tending], None]:
    def spoil(tending: Tending) -> None:
        tenure = getattr(tending, who).roster_entry.tenures.get()
        tending.scene.participations.filter(account=tenure.player_data.account).delete()

    return spoil


def _fighting(who: str) -> Callable[[Tending], None]:
    return lambda tending: CharacterEngagementFactory(character=getattr(tending, who))


def _too_little_resonance(tending: Tending) -> None:
    tending.balance.balance = 2
    tending.balance.save(update_fields=["balance"])


REFUSALS: tuple[tuple[Callable[[Tending], None], type[Exception]], ...] = (
    (_wrong_kind(TreatmentTargetKind.PENDING_ALTERATION), TreatmentTargetMismatch),
    (_wrong_kind(TreatmentTargetKind.AFTERMATH), TreatmentTargetMismatch),
    (_wrong_kind(TreatmentTargetKind.PRIMARY), TreatmentTargetMismatch),
    (_another_conditions_aftermath, TreatmentParentMismatch),
    (_another_condition, TreatmentParentMismatch),
    (_no_bond, NoSupportingBondThread),
    (_somebody_elses_bond, NoSupportingBondThread),
    (_a_bond_to_another, NoSupportingBondThread),
    (_a_retired_bond, NoSupportingBondThread),
    (_the_scene_is_over, TreatmentScenePrerequisiteFailed),
    (_absent("helper"), TreatmentScenePrerequisiteFailed),
    (_absent("patient"), TreatmentScenePrerequisiteFailed),
    (_fighting("helper"), HelperEngagedForTreatment),
    (_fighting("patient"), HelperEngagedForTreatment),
    (_too_little_resonance, TreatmentResonanceInsufficient),
)


class WhatATreatmentIsRefusedFor(HypothesisTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.success = CheckOutcomeFactory(name="Success", success_level=1)

    def _balance(self, tending: Tending) -> int:
        rows = CharacterResonance.objects.filter(pk=tending.balance.pk)
        return rows.values_list("balance", flat=True)[0]

    def test_each_unmet_condition_refuses_before_any_roll(self) -> None:
        for spoil, refusal in REFUSALS:
            with self.subTest(refusal=refusal.__name__, spoil=spoil.__name__):
                tending = Tending()
                spoil(tending)
                before = self._balance(tending)

                with force_check_outcome(self.success) as roll, self.assertRaises(refusal):
                    tending.attempt()

                self.assertEqual(roll.calls, [])
                self.assertEqual(self._balance(tending), before)
                self.assertFalse(TreatmentAttempt.objects.exists())

    def test_with_all_met_it_is_tried_and_paid_for_and_not_twice_in_one_scene(self) -> None:
        tending = Tending()

        with force_check_outcome(self.success):
            result = tending.attempt()

        self.assertTrue(result.effect_applied)
        self.assertEqual((self._balance(tending), result.attempt.resonance_spent), (7, 3))
        # The same treatment for the same patient, on another of their aftermaths.
        tending.effect = tending.lasting(tending.soulfray)
        with force_check_outcome(self.success), self.assertRaises(TreatmentAlreadyAttempted):
            tending.attempt()

    def test_a_magical_treatment_works_in_a_fight(self) -> None:
        """#2668: a technique's treatment lifts the engagement gate."""
        tending = Tending()
        for who in (tending.helper, tending.patient):
            CharacterEngagementFactory(character=who)

        with force_check_outcome(self.success):
            self.assertTrue(tending.attempt(skip_engagement_gate=True).effect_applied)

    def test_a_wound_is_tended_once_by_each_healer(self) -> None:
        """#2644: "each healer gets exactly one tending per wound, ever"."""
        patient = CharacterSheetFactory()
        CharacterVitalsFactory(character_sheet=patient, health=20, max_health=100)
        gash = ConditionTemplateFactory()
        effect = ConditionInstanceFactory(target=patient.character, condition=gash, severity=9)
        Wound.objects.create(
            character_sheet=patient,
            kind=WoundKind.MAJOR,
            condition_instance=effect,
            damage_taken=40,
        )
        treatment = TreatmentTemplateFactory(
            target_kind=TreatmentTargetKind.PRIMARY,
            target_condition=gash,
            scene_required=False,
            once_per_scene_per_helper=False,
            once_per_wound_per_helper=True,
            mend_on_success=10,
        )

        def tend(helper: CharacterSheet) -> int:
            with force_check_outcome(self.success):
                return perform_treatment(
                    helper_sheet=helper,
                    target_sheet=patient,
                    scene=SceneFactory(is_active=True),
                    treatment=treatment,
                    target_effect=effect,
                ).health_mended

        first = CharacterSheetFactory()
        self.assertEqual(tend(first), 10)
        with self.assertRaises(TreatmentAlreadyAttempted):
            tend(first)
        self.assertEqual(tend(CharacterSheetFactory()), 10)
