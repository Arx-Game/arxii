"""A grip has one physical owner in a scene and in combat."""

from datetime import timedelta
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase, tag
from django.utils import timezone

from evennia_extensions.factories import CharacterFactory
from world.combat.clash_meters import contribute, projection
from world.combat.constants import ClashStatus, LockPcRole
from world.combat.factories import CombatParticipantFactory, LockClashFactory
from world.combat.round_context import CombatRoundContext
from world.conditions.constants import BreakFreeOutcome
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionStruggleBandFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import (
    _resolve_break_free_outcome,
    advance_condition_severity,
    apply_condition,
    available_rally_holds,
    decay_condition_severity,
    rally_attempt_spent,
    resist_attempt_spent,
    stamp_rally_attempt,
)
from world.conditions.severity_meters import intervals, move


class GripTests(TestCase):
    def setUp(self):
        self.template = ConditionTemplateFactory(
            is_clash_lock=True,
            clash_lock_strength=12,
            is_visible_to_others=True,
        )
        self.first = ConditionStageFactory(
            condition=self.template, stage_order=1, severity_threshold=0, rounds_to_next=None
        )
        self.second = ConditionStageFactory(
            condition=self.template, stage_order=2, severity_threshold=6, rounds_to_next=None
        )
        self.grip = ConditionInstanceFactory(
            condition=self.template, current_stage=self.first, severity=3, is_aware=True
        )

    def test_same_instance_enters_and_leaves_combat(self):
        grip = self.grip
        self.assertEqual(move(grip, "apply"), (3, self.first))
        advance_condition_severity(grip, 1, apply_build_rate=False)
        clash = LockClashFactory(grip=grip, lock_pc_role=LockPcRole.SUSTAINING)
        self.assertEqual(contribute(clash, 99, 1, None), (9, None))
        self.assertEqual(grip.current_stage, self.second)
        self.assertEqual(contribute(clash, 20, 2, None), (12, None))
        self.assertEqual(contribute(clash, 20, 3, None), (12, None))
        self.assertEqual(projection(clash)["value"], 12)
        decay_condition_severity(grip, 1, event="rally")
        self.assertEqual(projection(clash)["value"], 11)
        decay_condition_severity(grip, 20)
        self.assertEqual((grip.current_stage, grip.severity), (self.first, 3))
        decay_condition_severity(grip, 3)
        clash.refresh_from_db()
        self.assertEqual(clash.status, ClashStatus.RESOLVED)

    @tag("regression")
    def test_a_grip_that_was_broken_can_be_laid_again(self):
        """Regression for a grip that nobody could lay on the same target a second time, since
        the row it had faded to was not looked for. It starts as it does on anybody else."""
        advance_condition_severity(self.grip, 4, apply_build_rate=False)
        decay_condition_severity(self.grip, 20)
        decay_condition_severity(self.grip, 20)
        self.assertIsNotNone(self.grip.resolved_at)
        captor = CharacterFactory()

        again, new = (
            apply_condition(target, self.template, severity=9, source_character=captor).instance
            for target in (self.grip.target, CharacterFactory())
        )

        self.assertEqual(again, self.grip)
        self.assertIsNone(again.resolved_at)
        self.assertEqual(again.current_stage, self.first)
        self.assertEqual(again.severity, new.severity)
        self.assertEqual(again.source_character, captor)

    @tag("regression")
    def test_a_grip_that_one_holds_is_not_lost_when_another_lays_it_too(self):
        """Regression for a second captor's cast, which broke off with an error. The struggle
        goes on where it stands, and the first captor holds it."""
        captor = CharacterFactory()
        self.grip.source_character = captor
        self.grip.save(update_fields=["source_character"])
        advance_condition_severity(self.grip, 1, apply_build_rate=False)

        result = apply_condition(
            self.grip.target, self.template, severity=2, source_character=CharacterFactory()
        )

        self.assertTrue(result.success)
        self.assertEqual((self.grip.severity, self.grip.source_character), (4, captor))

    def test_escape_moves_down_and_private_hold_has_no_projection(self):
        clash = LockClashFactory(grip=self.grip, lock_pc_role=LockPcRole.ESCAPING)
        self.assertEqual(contribute(clash, 1, 1, None), (2, None))
        self.template.is_visible_to_others = False
        self.template.save()
        self.assertIsNone(projection(clash))
        self.grip.delete()
        clash.refresh_from_db()
        self.assertEqual(clash.status, ClashStatus.RESOLVED)
        self.assertIsNone(clash.grip_id)

    def test_shatter_requires_explicit_band(self):
        advance_condition_severity(self.grip, 4, apply_build_rate=False)
        eased = _resolve_break_free_outcome(self.grip, None, 2)
        self.assertFalse(eased.broke_free)
        self.assertEqual(self.grip.current_stage, self.first)
        band = ConditionStruggleBandFactory(
            condition=self.template, break_free_result=BreakFreeOutcome.SHATTERED
        )
        self.assertTrue(_resolve_break_free_outcome(self.grip, band.outcome, 2).broke_free)

    def test_expiry_retires_the_locked_context(self):
        from world.conditions.services import _process_duration_and_progression
        from world.conditions.types import RoundTickResult

        clash = LockClashFactory(grip=self.grip)
        self.grip.rounds_remaining = 1
        self.grip.save(update_fields=["rounds_remaining"])
        _process_duration_and_progression(self.grip.target, RoundTickResult())
        clash.refresh_from_db()
        self.assertEqual(clash.status, ClashStatus.RESOLVED)
        self.assertIsNone(clash.grip_id)

    def test_incomplete_intervals_are_rejected(self):
        self.second.severity_threshold = 1
        with self.assertRaises(ValidationError):
            intervals(self.template, [self.first, self.second])

    def test_distinct_attempt_clocks_across_round_boundaries(self):
        participant = CombatParticipantFactory()
        context = CombatRoundContext(participant)
        now = timezone.now()
        participant.encounter.round_number = 1
        participant.encounter.round_started_at = now
        grip = self.grip
        grip.last_resist_attempt_at = now - timedelta(seconds=59)
        self.assertTrue(resist_attempt_spent(grip, context))
        self.assertFalse(rally_attempt_spent(grip, context))
        grip.last_resist_attempt_at = now - timedelta(seconds=60)
        self.assertFalse(resist_attempt_spent(grip, context))
        with patch("world.conditions.services.timezone.now", return_value=now):
            stamp_rally_attempt(grip)
        self.assertFalse(available_rally_holds([grip], context))
        participant.encounter.round_number = 2
        participant.encounter.round_started_at = now + timedelta(seconds=1)
        self.assertTrue(available_rally_holds([grip], context))
        for seconds, spent in [(59, True), (60, False)]:
            with patch(
                "world.conditions.services.timezone.now",
                return_value=now + timedelta(seconds=seconds),
            ):
                self.assertEqual(rally_attempt_spent(grip, None), spent)
