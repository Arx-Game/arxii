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

from django.test import tag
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
from world.conditions.services import (
    get_treatment_candidates,
    has_condition,
    perform_treatment,
)
from world.conditions.test_helpers import forget_rolled_back_rows
from world.conditions.types import TreatmentOutcome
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
    ) -> tuple[CharacterSheet, TreatmentOutcome]:
        helper = CharacterSheetFactory()
        self.scene = SceneFactory(is_active=True)
        outcome = CheckOutcomeFactory(name=f"<at {level}>", success_level=level)
        with force_check_outcome(outcome):
            result = perform_treatment(
                helper_sheet=helper,
                target_sheet=patient,
                scene=self.scene,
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
        self.assertEqual((result.severity_reduced, result.effect_applied), (eased, level >= 0))
        strain = backlash if level < 0 else 0
        hers = ConditionInstance.objects.filter(target=helper.character, condition=soulfray)
        self.assertEqual(list(hers.values_list("severity", flat=True)), [strain] if strain else [])
        # The record the scene's treatment history reads.
        kept = TreatmentAttempt.objects.get(pk=result.attempt.pk)
        self.assertEqual((kept.helper_id, kept.target_id), (helper.pk, patient.pk))
        self.assertEqual((kept.scene, kept.treatment), (self.scene, treatment))
        self.assertEqual(
            (kept.target_condition_instance, kept.target_pending_alteration), (effect, None)
        )
        self.assertEqual(
            (kept.severity_reduced, kept.tiers_reduced, kept.helper_backlash_applied),
            (eased, 0, strain),
        )
        self.assertEqual((kept.resonance_spent, kept.anima_spent), (0, 0))

    def _mend(
        self,
        level: int,
        mends: tuple[int, int, int],
        *,
        damage: int = 40,
        health: int = 20,
        multiplier: int = 0,
        **extra: object,
    ) -> int:
        """Treat a wound of ``damage`` on someone with ``health`` of 100; the health it gave.

        The wound's condition is at severity 9 and any treatment that takes eases it by 1.
        """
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
            **_reductions((1, 1, 1)),
        )

        _helper, result = self._treat(level, treatment, patient, effect, **extra)

        mended = result.health_mended
        self.assertEqual(result.attempt.health_mended, mended)
        self.assertEqual(Wound.objects.get(pk=wound.pk).health_mended_total, mended)
        now = CharacterVitals.objects.filter(character_sheet=patient)
        self.assertEqual(now.values_list("health", flat=True)[0], health + mended)
        # The mend and the easing of the wound's condition land together.
        eased = int(level >= 0)
        self.assertEqual((result.severity_reduced, result.effect_applied), (eased, eased == 1))
        row = ConditionInstance.objects.filter(pk=effect.pk)
        self.assertEqual(row.values_list("severity", flat=True)[0], 9 - eased)
        return mended

    @FEWER
    @given(
        level=levels,
        mends=st.tuples(st.integers(1, 60), st.integers(1, 60), st.integers(1, 60)),
        damage=st.integers(1, 120),
        health=st.integers(1, 99),
    )
    @example(level=1, mends=(20, 10, 5), damage=40, health=20)
    @example(level=2, mends=(100, 10, 5), damage=40, health=20)
    @example(level=2, mends=(20, 10, 5), damage=1000, health=99)
    @example(level=-1, mends=(20, 10, 5), damage=40, health=20)
    def test_a_mend_stops_short_of_the_whole_wound(
        self, level: int, mends: tuple[int, int, int], damage: int, health: int
    ) -> None:
        mended = self._mend(level, mends, damage=damage, health=health)

        most = int(Fraction(3, 4) * damage)
        self.assertEqual(mended, min(_authored(TIERS[level], mends), most, 100 - health))

    @FEWER
    @given(level=st.sampled_from((0, 1, 2)), multiplier=st.integers(0, 5), power=st.integers(0, 40))
    @example(level=1, multiplier=2, power=5)
    @example(level=1, multiplier=5, power=1000)
    def test_power_adds_to_a_mend_under_the_same_limit(
        self, level: int, multiplier: int, power: int
    ) -> None:
        """#3391: the multiplier times the caster's power; 30 is the most of a 40 wound."""
        mends = (20, 10, 5)

        mended = self._mend(level, mends, multiplier=multiplier, power_intensity=power)

        self.assertEqual(mended, min(_authored(TIERS[level], mends) + multiplier * power, 30))

    def test_with_no_multiplier_written_power_changes_nothing(self) -> None:
        """The field's own default: the treatments written before #3391 mend as they did."""
        self.assertEqual(self._mend(1, (20, 10, 5)), 10)
        for power in (0, 10, 100):
            with self.subTest(power=power):
                self.assertEqual(self._mend(1, (20, 10, 5), power_intensity=power), 10)

    def test_a_failure_mends_nothing_however_much_power(self) -> None:
        for level in (-1, -2):
            for multiplier, power in ((0, 0), (5, 1000)):
                with self.subTest(level=level, multiplier=multiplier, power=power):
                    mended = self._mend(
                        level, (20, 10, 5), multiplier=multiplier, power_intensity=power
                    )
                    self.assertEqual(mended, 0)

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
        self.assertEqual(result.helper_backlash_applied, int(level < 0))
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


def _fighting_with_no_scene_or_bond_asked(tending: Tending) -> None:
    tending.treatment.scene_required = False
    tending.treatment.requires_bond = False
    tending.treatment.resonance_cost = 0
    tending.bond = None
    _fighting("helper")(tending)


def _too_little_resonance(tending: Tending) -> None:
    tending.balance.balance = 2
    tending.balance.save(update_fields=["balance"])


class WhatATreatmentIsRefusedFor(HypothesisTestCase):
    """``Tending`` meets every condition; each case spoils one of them."""

    def setUp(self) -> None:
        super().setUp()
        self.success = CheckOutcomeFactory(name="Success", success_level=1)

    def _balance(self, tending: Tending) -> int:
        rows = CharacterResonance.objects.filter(pk=tending.balance.pk)
        return rows.values_list("balance", flat=True)[0]

    def _assert_refused(
        self, refusal: type[Exception], *spoilers: Callable[[Tending], None]
    ) -> None:
        """Each spoiled treatment is refused before any roll, with nothing spent or kept."""
        for number, spoil in enumerate(spoilers):
            with self.subTest(spoil=f"{number} {spoil.__name__}"):
                tending = Tending()
                spoil(tending)
                before = self._balance(tending)

                with force_check_outcome(self.success) as roll, self.assertRaises(refusal):
                    tending.attempt()

                self.assertEqual(roll.calls, [])
                self.assertEqual(self._balance(tending), before)
                self.assertFalse(TreatmentAttempt.objects.exists())

    def test_a_scar_and_a_condition_each_take_their_own_kind_of_treatment(self) -> None:
        self._assert_refused(
            TreatmentTargetMismatch,
            _wrong_kind(TreatmentTargetKind.PENDING_ALTERATION),
            _wrong_kind(TreatmentTargetKind.AFTERMATH),
            _wrong_kind(TreatmentTargetKind.PRIMARY),
        )

    def test_it_must_be_the_condition_the_treatment_is_for(self) -> None:
        self._assert_refused(
            TreatmentParentMismatch, _another_conditions_aftermath, _another_condition
        )

    def test_a_bonded_treatment_needs_a_live_bond_of_hers_with_the_patient(self) -> None:
        self._assert_refused(
            NoSupportingBondThread,
            _no_bond,
            _somebody_elses_bond,
            _a_bond_to_another,
            _a_retired_bond,
        )

    def test_the_scene_must_be_open_and_hold_them_both(self) -> None:
        self._assert_refused(
            TreatmentScenePrerequisiteFailed,
            _the_scene_is_over,
            _absent("helper"),
            _absent("patient"),
        )

    def test_neither_may_be_in_a_fight(self) -> None:
        self._assert_refused(
            HelperEngagedForTreatment,
            _fighting("helper"),
            _fighting("patient"),
            _fighting_with_no_scene_or_bond_asked,
        )

    def test_a_helper_short_of_resonance_is_refused(self) -> None:
        self._assert_refused(TreatmentResonanceInsufficient, _too_little_resonance)

    def test_with_all_met_it_is_tried_and_paid_for(self) -> None:
        tending = Tending()

        with force_check_outcome(self.success):
            result = tending.attempt()

        self.assertTrue(result.effect_applied)
        self.assertEqual((self._balance(tending), result.attempt.resonance_spent), (7, 3))

    def test_the_same_treatment_is_not_tried_twice_in_one_scene(self) -> None:
        """Not on another of the patient's aftermaths, nor on another of their scars."""
        for kind in (TreatmentTargetKind.AFTERMATH, TreatmentTargetKind.PENDING_ALTERATION):
            with self.subTest(kind=kind):
                tending = Tending()
                tending.treatment.target_kind = kind
                scars = kind == TreatmentTargetKind.PENDING_ALTERATION
                first, second = (
                    PendingAlterationFactory(character=tending.patient, tier=3)
                    if scars
                    else tending.lasting(tending.soulfray)
                    for _ in range(2)
                )
                tending.effect = first
                with force_check_outcome(self.success):
                    self.assertTrue(tending.attempt().effect_applied)

                tending.effect = second
                with (
                    force_check_outcome(self.success) as roll,
                    self.assertRaises(TreatmentAlreadyAttempted),
                ):
                    tending.attempt()

                self.assertEqual(roll.calls, [])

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
        self.assertEqual(CharacterVitals.objects.get(character_sheet=patient).health, 40)


class AConditionNoWoundCarries(HypothesisTestCase):
    """A blow that took no health can leave a wound condition and no wound (#6238).

    The patient also has an open wound, whose own condition is another one.
    """

    def setUp(self) -> None:
        super().setUp()
        self.tending = Tending()
        self.patient = self.tending.patient
        CharacterVitalsFactory(character_sheet=self.patient, health=20, max_health=100)
        self.gash = ConditionTemplateFactory()
        self.condition = ConditionInstanceFactory(
            target=self.patient.character, condition=self.gash, severity=9
        )
        self.wound = Wound.objects.create(
            character_sheet=self.patient,
            kind=WoundKind.MAJOR,
            condition_instance=ConditionInstanceFactory(target=self.patient.character),
            damage_taken=40,
        )
        self.treatment = TreatmentTemplateFactory(
            target_kind=TreatmentTargetKind.PRIMARY,
            target_condition=self.gash,
            once_per_scene_per_helper=False,
            once_per_wound_per_helper=True,
            mend_on_success=10,
            **_reductions((1, 1, 1)),
        )

    def _offers(self) -> list[tuple[object, object]]:
        """The condition and the wound of each offer of the treatment."""
        found = get_treatment_candidates(self.tending.helper, self.patient, self.tending.scene)
        return [
            (offer["target_effect"], offer["wound"])
            for offer in found
            if offer["treatment"] == self.treatment
        ]

    @tag("regression")
    def test_it_is_offered_beside_the_wounds_and_treated_alone(self) -> None:
        """Regression for #6238. It could not be treated while any wound was open."""
        self.assertEqual(self._offers(), [(None, self.wound), (self.condition, None)])

        with force_check_outcome(CheckOutcomeFactory(name="Success", success_level=1)):
            result = perform_treatment(
                helper_sheet=self.tending.helper,
                target_sheet=self.patient,
                scene=self.tending.scene,
                treatment=self.treatment,
                target_effect=self.condition,
            )

        self.assertEqual((result.severity_reduced, result.health_mended), (1, 0))
        self.assertIsNone(result.attempt.target_wound)
        # The healer's one try on the wound is still theirs; the one on the condition is spent.
        self.assertEqual(self._offers(), [(None, self.wound)])
