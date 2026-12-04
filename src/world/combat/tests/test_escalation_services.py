"""Tests for the escalation tick + graded control pace check (#872, Task 5)."""

from unittest import mock

from django.test import TestCase, override_settings

from world.checks.test_helpers import force_check_outcome
from world.combat.constants import ParticipantStatus
from world.combat.escalation import apply_escalation_tick
from world.combat.factories import (
    CombatEncounterFactory,
    CombatParticipantFactory,
    EscalationCurveFactory,
)
from world.mechanics.constants import EngagementType
from world.mechanics.engagement import CharacterEngagement
from world.mechanics.services import begin_engagement
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder


def _fake_check(success_level):
    """Build a perform_check stand-in returning an outcome with success_level."""
    outcome = mock.Mock()
    outcome.success_level = success_level
    result = mock.Mock()
    result.outcome = outcome

    def check_fn(character, check_type, target_difficulty=0, extra_modifiers=0, **kwargs):
        return result

    return check_fn


@override_settings(SEED_SAMPLE_CONTENT=True)  # EscalationCurveFactory's pace_check_type gates
class EscalationTickTests(TestCase):
    def setUp(self):
        ensure_level_ladder()
        self.curve = EscalationCurveFactory(
            start_round=2,
            intensity_step=2,
            control_step_on_success=2,
            control_step_on_partial=1,
            control_step_on_botch=-1,
            max_escalation_level=0,
        )
        self.encounter = CombatEncounterFactory(escalation_curve=self.curve)
        self.encounter.round_number = 2
        self.encounter.save(update_fields=["round_number"])
        self.participant = CombatParticipantFactory(
            encounter=self.encounter, status=ParticipantStatus.ACTIVE
        )
        self.character = self.participant.character_sheet.character
        begin_engagement(self.character, EngagementType.COMBAT, source=self.encounter)

    def _engagement(self):
        return CharacterEngagement.objects.get(character=self.character.sheet_data)

    def test_tick_bumps_intensity_and_level(self):
        results = apply_escalation_tick(self.encounter, check_fn=_fake_check(1))
        eng = self._engagement()
        self.assertEqual(eng.escalation_level, 1)
        self.assertEqual(eng.intensity_modifier, 2)
        self.assertEqual(eng.control_modifier, 2)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].pace_success_level, 1)

    def test_partial_gains_partial_control(self):
        apply_escalation_tick(self.encounter, check_fn=_fake_check(0))
        self.assertEqual(self._engagement().control_modifier, 1)

    def test_failure_gains_no_control(self):
        apply_escalation_tick(self.encounter, check_fn=_fake_check(-1))
        self.assertEqual(self._engagement().control_modifier, 0)

    def test_botch_loses_control(self):
        apply_escalation_tick(self.encounter, check_fn=_fake_check(-2))
        self.assertEqual(self._engagement().control_modifier, -1)

    def test_no_tick_before_start_round(self):
        self.encounter.round_number = 1
        self.encounter.save(update_fields=["round_number"])
        results = apply_escalation_tick(self.encounter, check_fn=_fake_check(1))
        self.assertEqual(results, [])
        self.assertEqual(self._engagement().escalation_level, 0)

    def test_no_tick_without_curve(self):
        self.encounter.escalation_curve = None
        self.encounter.save(update_fields=["escalation_curve"])
        results = apply_escalation_tick(self.encounter, check_fn=_fake_check(1))
        self.assertEqual(results, [])

    def test_cap_stops_ramp(self):
        self.curve.max_escalation_level = 1
        self.curve.save(update_fields=["max_escalation_level"])
        apply_escalation_tick(self.encounter, check_fn=_fake_check(1))
        results = apply_escalation_tick(self.encounter, check_fn=_fake_check(1))
        eng = self._engagement()
        self.assertEqual(eng.escalation_level, 1)
        self.assertEqual(eng.intensity_modifier, 2)
        self.assertTrue(results[0].capped)

    def test_difficulty_scales_with_level(self):
        captured = []

        def spy_check(character, check_type, target_difficulty=0, extra_modifiers=0, **kwargs):
            captured.append(target_difficulty)
            outcome = mock.Mock()
            outcome.success_level = 1
            result = mock.Mock()
            result.outcome = outcome
            return result

        self.curve.pace_difficulty_base_level = 1
        self.curve.pace_difficulty_per_level_tenths = 10
        self.curve.save(
            update_fields=["pace_difficulty_base_level", "pace_difficulty_per_level_tenths"]
        )
        apply_escalation_tick(self.encounter, check_fn=spy_check)
        apply_escalation_tick(self.encounter, check_fn=spy_check)
        # level increments before the check: Normal one level above the level 1 scene (18) plus
        # one level's width (8) per escalation level
        self.assertEqual(captured, [26, 34])

    def test_missing_engagement_recreated(self):
        CharacterEngagement.objects.filter(character=self.character.sheet_data).delete()
        results = apply_escalation_tick(self.encounter, check_fn=_fake_check(1))
        self.assertEqual(len(results), 1)
        self.assertEqual(self._engagement().escalation_level, 1)

    def test_noncombat_engagement_skipped(self):
        eng = self._engagement()
        eng.engagement_type = EngagementType.CHALLENGE
        eng.save(update_fields=["engagement_type"])
        results = apply_escalation_tick(self.encounter, check_fn=_fake_check(1))
        self.assertEqual(results, [])
        self.assertEqual(self._engagement().escalation_level, 0)

    def test_default_check_arm_uses_perform_check(self):
        """Default arm (no check_fn) delegates to real perform_check via force_check_outcome."""
        self.curve.pace_difficulty_base_level = 1
        self.curve.pace_difficulty_per_level_tenths = 10
        self.curve.save(
            update_fields=["pace_difficulty_base_level", "pace_difficulty_per_level_tenths"]
        )

        forced_outcome = CheckOutcomeFactory(name="EscSuccess", success_level=1)
        with force_check_outcome(forced_outcome) as capture:
            results = apply_escalation_tick(self.encounter)

        eng = self._engagement()
        # escalation_level should have stepped to 1
        self.assertEqual(eng.escalation_level, 1)
        # control_modifier stepped by control_step_on_success (2) for success_level==1
        self.assertEqual(eng.control_modifier, self.curve.control_step_on_success)
        # capture recorded the curve's check_type and computed difficulty (Normal one level
        # above the level 1 scene, 18, plus one level's width of 8 per escalation level)
        self.assertEqual(capture.check_type, self.curve.pace_check_type)
        self.assertEqual(capture.target_difficulty, 26)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].escalation_level, 1)
