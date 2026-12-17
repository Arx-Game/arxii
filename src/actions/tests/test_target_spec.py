from django.test import TestCase

from actions.base import Action
from actions.constants import TargetKind
from actions.types import TargetSpec, TargetType


class TargetSpecTests(TestCase):
    def test_target_spec_construction(self) -> None:
        spec = TargetSpec(kind=TargetKind.PERSONA, cardinality=TargetType.SINGLE)
        self.assertEqual(spec.kind, TargetKind.PERSONA)
        self.assertEqual(spec.cardinality, TargetType.SINGLE)


class ActionBaseClassFieldsTests(TestCase):
    def test_action_has_target_kind_default_none(self) -> None:
        self.assertIsNone(Action.target_kind)


class PersonaTargetedActionSubclassTests(TestCase):
    def test_whisper_action_targets_persona(self) -> None:
        from actions.definitions.communication import WhisperAction

        self.assertEqual(WhisperAction.target_kind, TargetKind.PERSONA)
