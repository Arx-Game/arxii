"""The database's own rules for a stored ConsequenceOutcome: one source, one style shape.

What ``record_consequence_outcome`` stores is a property in
``integration_tests/fuzz/test_recorded_roll_properties.py``.
"""

from __future__ import annotations

from django.test import TestCase, tag

from actions.factories import ConsequencePoolFactory
from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.scenes.factories import InteractionFactory


@tag("postgres")
class ConsequenceOutcomeConstraintTests(TestCase):
    """DB-level CheckConstraint: exactly one source must be set.

    These tests run on PostgreSQL only — SQLite does not enforce CHECK
    constraints at the DB level.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        cls.check_type = CheckTypeFactory()
        cls.pool = ConsequencePoolFactory()
        cls.interaction = InteractionFactory()

    def test_both_null_rejected(self) -> None:
        """Both combat_interaction and challenge_record null → IntegrityError."""
        from django.db import IntegrityError, transaction

        from world.checks.outcome_models import ConsequenceOutcome

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ConsequenceOutcome.objects.create(
                    character=self.sheet,
                    check_type=self.check_type,
                    pool=self.pool,
                    combat_interaction=None,
                    challenge_record=None,
                )

    def test_both_set_rejected(self) -> None:
        """Both combat_interaction and challenge_record set → IntegrityError."""
        from django.db import IntegrityError, transaction

        from world.checks.outcome_models import ConsequenceOutcome
        from world.mechanics.factories import ChallengeApproachFactory, ChallengeTemplateFactory
        from world.mechanics.models import ChallengeInstance, CharacterChallengeRecord

        template = ChallengeTemplateFactory()
        room = ObjectDBFactory(db_key="Constraint Room")
        record = CharacterChallengeRecord.objects.create(
            character=self.sheet,
            challenge_instance=ChallengeInstance.objects.create(
                template=template, location=room, target_object=room
            ),
            approach=ChallengeApproachFactory(challenge_template=template),
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ConsequenceOutcome.objects.create(
                    character=self.sheet,
                    check_type=self.check_type,
                    pool=self.pool,
                    combat_interaction=self.interaction,
                    combat_interaction_timestamp=self.interaction.timestamp,
                    challenge_record=record,
                )


class StyleSnapshotShapeTests(TestCase):
    """A roll's combat style snapshot is one of three shapes (#4884): no style, a style
    whose skill counted (its rating, no lapse) or a lapsed style (its reason, no rating)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        cls.check_type = CheckTypeFactory()
        cls.interaction = InteractionFactory()

    def _row(self, **style: object) -> None:
        from world.checks.outcome_models import ConsequenceOutcome

        ConsequenceOutcome.objects.create(
            character=self.sheet,
            check_type=self.check_type,
            combat_interaction=self.interaction,
            combat_interaction_timestamp=self.interaction.timestamp,
            **style,
        )

    def test_the_three_shapes_are_accepted(self) -> None:
        self._row()
        self._row(style_name="The Daring Dance", style_skill_rating=20)
        self._row(style_name="The Daring Dance", style_lapse_note="heavy armor is not this style's")

    def test_a_lapse_with_a_rating_or_no_name_is_refused(self) -> None:
        from django.db import IntegrityError, transaction

        for bad in (
            {"style_name": "The Daring Dance", "style_skill_rating": 20, "style_lapse_note": "x"},
            {"style_lapse_note": "heavy armor is not this style's"},
            {"style_skill_rating": 20},
        ):
            with self.subTest(bad=bad), self.assertRaises(IntegrityError), transaction.atomic():
                self._row(**bad)
