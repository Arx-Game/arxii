"""Two faults ``perform_treatment`` must not hide or repeat.

What a treatment does and when it is refused is in
``integration_tests/fuzz/test_treatment_properties.py``.
"""

from unittest.mock import MagicMock, patch

from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.conditions.constants import TreatmentTargetKind
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionTemplateFactory,
    TreatmentTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.conditions.services import perform_treatment
from world.magic.factories import (
    CharacterAnimaFactory,
    SoulfrayConfigFactory,
)
from world.scenes.factories import SceneFactory
from world.traits.factories import CheckOutcomeFactory


def _make_check_result(success_level: int):
    """Build a mock CheckResult with a real CheckOutcome row."""
    outcome = CheckOutcomeFactory(
        name=f"Outcome_sl_{success_level}_{id(object())}",
        success_level=success_level,
    )
    result = MagicMock()
    result.outcome = outcome
    result.success_level = success_level
    return result


def _make_treatment(  # noqa: PLR0913
    target_kind=TreatmentTargetKind.AFTERMATH,
    requires_bond=False,
    scene_required=True,
    once_per_scene_per_helper=True,
    resonance_cost=0,
    anima_cost=0,
    backlash_severity_on_failure=0,
    backlash_target_condition=None,
    reduction_on_crit=5,
    reduction_on_success=3,
    reduction_on_partial=1,
    reduction_on_failure=0,
    target_condition=None,
):
    """Build a TreatmentTemplate with sensible defaults for tests."""
    parent = target_condition or ConditionTemplateFactory()
    return TreatmentTemplateFactory(
        target_kind=target_kind,
        target_condition=parent,
        requires_bond=requires_bond,
        scene_required=scene_required,
        once_per_scene_per_helper=once_per_scene_per_helper,
        resonance_cost=resonance_cost,
        anima_cost=anima_cost,
        backlash_severity_on_failure=backlash_severity_on_failure,
        backlash_target_condition=backlash_target_condition,
        reduction_on_crit=reduction_on_crit,
        reduction_on_success=reduction_on_success,
        reduction_on_partial=reduction_on_partial,
        reduction_on_failure=reduction_on_failure,
        check_type=CheckTypeFactory(),
    )


# =============================================================================
# Gate 6 — Duplicate gate
# =============================================================================


class TreatmentDuplicateGateTests(TestCase):
    """Gate 6: same (helper, target, scene, treatment) combo must not repeat."""

    def test_non_unique_integrity_error_propagates(self):
        """Non-unique IntegrityError (e.g. FK violation cause) is not swallowed."""
        from django.db import IntegrityError

        helper_sheet = CharacterSheetFactory()
        target_sheet = CharacterSheetFactory()
        scene = SceneFactory(is_active=True)
        soulfray = ConditionTemplateFactory(name="Soulfray_IE")
        aftermath_cond = ConditionTemplateFactory(
            name="SoulAche_IE",
            parent_condition=soulfray,
        )
        treatment = _make_treatment(
            target_kind=TreatmentTargetKind.AFTERMATH,
            target_condition=soulfray,
            scene_required=False,
            once_per_scene_per_helper=False,
            reduction_on_success=1,
        )
        target_effect = ConditionInstanceFactory(condition=aftermath_cond, severity=10)

        # Simulate a non-unique IntegrityError: cause is a plain Exception (not UniqueViolation)
        fk_error = IntegrityError("FK violation")
        fk_error.__cause__ = Exception("foreign key constraint failed")

        with (
            patch("world.checks.services.perform_check") as mock_check,
            patch(
                "world.conditions.models.TreatmentAttempt.objects.create",
                side_effect=fk_error,
            ),
            self.assertRaises(IntegrityError),
        ):
            mock_check.return_value = _make_check_result(success_level=1)
            perform_treatment(
                helper_sheet=helper_sheet,
                target_sheet=target_sheet,
                scene=scene,
                treatment=treatment,
                target_effect=target_effect,
            )


# =============================================================================
# Anima cost: charged, never a gate
# =============================================================================


class TreatmentAnimaOverspendTests(TestCase):
    """A treatment's anima cost is never a refusal: the overspend goes through Soulfray."""

    def setUp(self):
        self.helper_sheet = CharacterSheetFactory()
        self.target_sheet = CharacterSheetFactory()
        self.scene = SceneFactory(is_active=True)
        self.soulfray = ConditionTemplateFactory(name="Soulfray_AG")
        SoulfrayConfigFactory(condition=self.soulfray)
        self.aftermath_cond = ConditionTemplateFactory(
            name="SoulAche_AG",
            parent_condition=self.soulfray,
        )
        self.treatment = TreatmentTemplateFactory(
            target_kind=TreatmentTargetKind.AFTERMATH,
            target_condition=self.soulfray,
            check_type=CheckTypeFactory(),
            requires_bond=False,
            scene_required=False,
            once_per_scene_per_helper=False,
            anima_cost=5,
            reduction_on_crit=5,
            reduction_on_success=3,
            reduction_on_partial=1,
            reduction_on_failure=0,
        )

    @tag("regression")
    @patch("world.checks.services.perform_check")
    def test_a_healer_short_of_anima_still_treats_and_takes_soulfray(self, mock_check):
        """Regression for #5023.

        A healer with less anima than the treatment costs was refused.
        """
        mock_check.return_value = _make_check_result(success_level=1)
        anima = CharacterAnimaFactory(character=self.helper_sheet, current=2, maximum=10)
        target_effect = ConditionInstanceFactory(
            target=self.target_sheet.character, condition=self.aftermath_cond, severity=10
        )

        result = perform_treatment(
            helper_sheet=self.helper_sheet,
            target_sheet=self.target_sheet,
            scene=self.scene,
            treatment=self.treatment,
            target_effect=target_effect,
        )

        self.assertEqual(result.severity_reduced, 3)
        self.assertEqual(result.attempt.anima_spent, 5)
        anima.refresh_from_db()
        self.assertEqual(anima.current, 0)
        self.assertTrue(
            ConditionInstance.objects.filter(
                target=self.helper_sheet.character, condition=self.soulfray
            ).exists()
        )
