"""Intangible personas stay targetable by area casts (#4742; was excluded in #1584 Task 8).

Uses direct ConditionInstance factory construction (not apply_condition) so these tests
run on the SQLite fast tier without hitting the PG-only DISTINCT ON path.
"""

from django.test import TestCase

from actions.constants import ActionTargetType
from evennia_extensions.factories import RoomFactory
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.magic.factories import (
    BinaryEffectTypeFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.magic.models.techniques import ConditionTargetKind
from world.magic.services.targeting import resolve_targets
from world.scenes.factories import PersonaFactory


class IntangibilityGateCastTests(TestCase):
    """An incorporeal bearer is protected by resistance, never by leaving the target set."""

    def _make_intangibility_instance(self, character_objectdb):
        """Build an active intangibility ConditionInstance directly via factory (SQLite-safe)."""
        category = ConditionCategoryFactory(grants_intangibility=True)
        template = ConditionTemplateFactory(category=category)
        return ConditionInstanceFactory(condition=template, target=character_objectdb)

    def test_intangible_persona_is_caught_by_an_area_cast(self):
        """An AREA cast includes the intangible persona alongside the tangible one."""
        tech = TechniqueFactory(
            target_type=ActionTargetType.AREA,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
        )
        TechniqueAppliedConditionFactory(technique=tech, target_kind=ConditionTargetKind.ALLY)

        initiator = PersonaFactory()
        intangible = PersonaFactory()
        tangible = PersonaFactory()

        room = RoomFactory()
        for persona in (initiator, intangible, tangible):
            persona.character_sheet.active_persona = persona
            persona.character_sheet.save(update_fields=["active_persona"])
            persona.character_sheet.character.location = room

        self._make_intangibility_instance(intangible.character_sheet.character)

        result = resolve_targets(
            technique=tech,
            initiator_persona=initiator,
            supplied_personas=[],
        )

        result_ids = {p.pk for p in result}
        self.assertIn(intangible.pk, result_ids, "Intangible persona is still an AREA target")
        self.assertIn(tangible.pk, result_ids, "Tangible persona must still appear in AREA result")
