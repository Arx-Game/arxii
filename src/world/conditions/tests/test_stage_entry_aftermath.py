"""Tests for apply_stage_entry_aftermath (Scope 6 §5.6).

Stage-entry aftermath hook: when a condition ascends to a new stage,
apply that stage's on_entry_conditions to the same target.
"""

from django.test import TestCase
from evennia.objects.models import ObjectDB

from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from flows.events.payloads import ConditionStageChangedPayload
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance, ConditionStageOnEntry
from world.conditions.services import (
    apply_stage_entry_aftermath,
)


def _create_room(key: str = "TestRoom") -> ObjectDB:
    return ObjectDBFactory(
        db_key=key,
        db_typeclass_path="typeclasses.rooms.Room",
    )


def _target_with_location():
    """Return a Character in a room, for use as condition target.

    emit_event is guarded on getattr(target, "location", None) — giving the
    target a real location ensures CONDITION_STAGE_CHANGED events fire.
    """
    room = _create_room()
    char = CharacterFactory()
    char.location = room
    return char


class ApplyStageEntryAftermathTests(TestCase):
    def test_multi_condition_stage_applies_all_aftermaths_in_one_fire(self):
        """A stage with two on_entry_conditions applies both in a single hook call."""
        template = ConditionTemplateFactory()
        stage1 = ConditionStageFactory(condition=template, stage_order=1, severity_threshold=1)
        stage3 = ConditionStageFactory(condition=template, stage_order=3, severity_threshold=6)

        aftermath_a = ConditionTemplateFactory()
        aftermath_b = ConditionTemplateFactory()
        ConditionStageOnEntry.objects.create(stage=stage3, condition=aftermath_a, severity=1)
        ConditionStageOnEntry.objects.create(stage=stage3, condition=aftermath_b, severity=2)

        target = _target_with_location()
        inst = ConditionInstanceFactory(
            target=target,
            condition=template,
            current_stage=stage1,
            severity=6,
        )

        payload = ConditionStageChangedPayload(
            target=target,
            instance=inst,
            old_stage=stage1,
            new_stage=stage3,
        )
        apply_stage_entry_aftermath(payload)

        a_inst = ConditionInstance.objects.filter(
            target=target, condition=aftermath_a, resolved_at__isnull=True
        ).first()
        b_inst = ConditionInstance.objects.filter(
            target=target, condition=aftermath_b, resolved_at__isnull=True
        ).first()
        self.assertIsNotNone(a_inst, "aftermath_a should be applied")
        self.assertIsNotNone(b_inst, "aftermath_b should be applied")
        self.assertEqual(a_inst.severity, 1)
        self.assertEqual(b_inst.severity, 2)
        self.assertIsNone(a_inst.resolved_at)
        self.assertIsNone(b_inst.resolved_at)
