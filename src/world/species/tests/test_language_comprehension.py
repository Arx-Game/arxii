"""comprehension_value: trained fluency plus active-condition fluency bonuses (#4090)."""

from __future__ import annotations

from django.test import TestCase

from actions.definitions.language import TrainLanguageAction
from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.factories import (
    ConditionInstanceFactory,
)
from world.mechanics.models import ModifierTarget
from world.progression.models.rewards import DevelopmentPoints
from world.species.factories import (
    LanguageFactory,
    make_language_with_target,
    make_understanding_condition,
)
from world.species.language_services import (
    comprehension_value,
)
from world.species.models import Language, LanguageTrainingConfig
from world.traits.factories import CharacterTraitValueFactory, TraitFactory
from world.traits.models import CharacterTraitValue, TraitType


class ComprehensionValueTests(TestCase):
    def setUp(self) -> None:
        ModifierTarget.clear_trait_cache()
        CharacterTraitValue.flush_instance_cache()
        self.sheet = CharacterSheetFactory()

    def test_no_trait_or_no_target_gives_trained_value(self) -> None:
        traitless = Language.objects.create(name="CompTestTraitless")
        self.assertEqual(comprehension_value(self.sheet, traitless), 0)
        bare_trait = TraitFactory(name="CompTestNoTarget", trait_type=TraitType.LANGUAGE)
        untargeted = LanguageFactory(name="CompTestNoTarget", trait=bare_trait)
        CharacterTraitValueFactory(character=self.sheet, trait=bare_trait, value=35)
        self.assertEqual(comprehension_value(self.sheet, untargeted), 35)


class ConditionDoesNotTrainOrTeachTests(TestCase):
    """F5: teaching and restricted self-study stay on trained fluency."""

    def setUp(self) -> None:
        ModifierTarget.clear_trait_cache()
        DevelopmentPoints.flush_instance_cache()
        CharacterTraitValue.flush_instance_cache()
        LanguageTrainingConfig.objects.flush_singleton_cache()
        self.room = ObjectDBFactory(
            db_key="CompTrainingRoom", db_typeclass_path="typeclasses.rooms.Room"
        )

    def _sheeted(self, key: str):
        character = CharacterFactory(db_key=key, location=self.room)
        return character, CharacterSheetFactory(character=character)

    def test_condition_fluent_teacher_is_not_a_fluent_teacher(self) -> None:
        language, target = make_language_with_target("CompTeachTongue")
        condition = make_understanding_condition("Placeholder Teacher Understanding", target)
        student, _student_sheet = self._sheeted("Student")
        teacher, teacher_sheet = self._sheeted("Teacher")
        ConditionInstanceFactory(target=teacher, condition=condition, severity=4)
        self.assertEqual(comprehension_value(teacher_sheet, language), 80)

        result = TrainLanguageAction().run(student, language_id=language.pk, teacher=teacher)

        self.assertTrue(result.success, result.message)
        self.assertTrue(result.data["self_study"])

    def test_restricted_self_study_at_trained_zero_is_still_refused(self) -> None:
        language, target = make_language_with_target("CompRestrictedTongue", restricted=True)
        condition = make_understanding_condition("Placeholder Student Understanding", target)
        student, student_sheet = self._sheeted("Student")
        ConditionInstanceFactory(target=student, condition=condition, severity=4)
        self.assertEqual(comprehension_value(student_sheet, language), 80)

        result = TrainLanguageAction().run(student, language_id=language.pk)

        self.assertFalse(result.success)
        self.assertEqual(
            result.message,
            f"No one can teach you {language.name}, and it is not a tongue "
            "you can puzzle out alone.",
        )
