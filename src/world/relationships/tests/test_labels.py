"""Label writes (#3957): declare, shift, end, awareness, mutual."""

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.relationships.constants import LabelAwareness, TypeValence
from world.relationships.exceptions import AwarenessBackwardError, TieError
from world.relationships.factories import RelationshipTypeFactory
from world.relationships.services import (
    advance_awareness,
    declare_label,
    get_or_create_side,
)


class DeclareLabelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.a = CharacterSheetFactory()
        cls.b = CharacterSheetFactory()
        cls.friend = RelationshipTypeFactory(name="Friend", valence=TypeValence.WARM)
        cls.lover = RelationshipTypeFactory(name="Lover", valence=TypeValence.WARM)

    def test_declare_unknown_awareness_raises(self):
        """Both the typed line and the web form refuse the word before it gets this far."""
        side = get_or_create_side(source=self.a.primary_persona, target=self.b.primary_persona)
        with self.assertRaises(TieError):
            declare_label(side=side, type=self.friend, awareness="bogus")

    def test_awareness_forward_only(self):
        side = get_or_create_side(source=self.a.primary_persona, target=self.b.primary_persona)
        label = declare_label(side=side, type=self.friend)
        advance_awareness(label=label, to=LabelAwareness.CLANDESTINE)
        self.assertIsNotNone(label.clandestine_at)
        advance_awareness(label=label, to=LabelAwareness.PUBLIC)
        self.assertIsNotNone(label.public_at)
        with self.assertRaises(AwarenessBackwardError):
            advance_awareness(label=label, to=LabelAwareness.CLANDESTINE)
        private = declare_label(side=side, type=self.lover)
        advance_awareness(label=private, to=LabelAwareness.PUBLIC)
        self.assertEqual(private.awareness, LabelAwareness.PUBLIC)
