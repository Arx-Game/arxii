"""Properties: a technique's capability comes only from casting it (#5503, ADR-5503).

Each property quotes the owner's ruling it states (2026-12-11, the #5423 and #5406
talk-throughs; the third from 2026-11-08):

- "-no- technique will ever be -entirely- passive. They'll always need to have some
  activated component." For any set of known techniques and grants, the agency value
  (``get_effective_capability_value``) equals the value the same character has knowing
  none of them.
- "activated by the technique and cost anima, and then that would grant the capability for
  some period of time." For any self condition a cast applies, the value while it lasts is
  the value before the cast plus the condition's scaled effect; once it ends the value is
  the value before the cast.
- "Lack of anima never greys it out." For any anima pool, an action a technique opens is
  offered and taking it casts the technique: the cast overspends into Soulfray instead of
  refusing.

Each example runs in its own transaction.
"""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.constants import ActionBackend
from actions.player_interface import dispatch_player_action, get_player_actions
from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome, seed_doubling_ladder
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import (
    get_effective_capability_level,
    get_effective_capability_value,
    remove_condition,
)
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    TechniqueAppliedConditionFactory,
    TechniqueCapabilityGrantFactory,
    TechniqueFactory,
)
from world.magic.models import CharacterAnima
from world.magic.models.techniques import ConditionTargetKind
from world.magic.services.condition_application import apply_technique_conditions
from world.magic.services.techniques import preview_technique_anima_cost
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeInstanceFactory,
    ChallengeTemplateFactory,
    ChallengeTemplatePropertyFactory,
    ObjectPropertyFactory,
    PropertyFactory,
)
from world.mechanics.models import ChallengeInstance
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import CheckOutcome

_GRANT = st.tuples(
    st.integers(min_value=1, max_value=10),  # base value
    st.integers(min_value=0, max_value=2),  # intensity multiplier
    st.integers(min_value=1, max_value=8),  # technique intensity
)


def _character_in(room):
    sheet = CharacterSheetFactory()
    character = sheet.character
    character.db_location = room
    character.save(update_fields=["db_location"])
    return sheet, character


class NoTechniqueIsEntirelyPassive(HypothesisTestCase):
    """Knowing techniques that grant a capability adds nothing to the agency value."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_doubling_ladder()

    @settings(deadline=None, max_examples=30)
    @given(level=st.integers(min_value=0, max_value=3), grants=st.lists(_GRANT, max_size=4))
    def test_known_grants_add_nothing(self, level: int, grants: list[tuple[int, int, int]]) -> None:
        capability = CapabilityTypeFactory(innate_level_tenths=level * 10)
        sheet, _character = _character_in(ObjectDBFactory())
        unknowing, _ = _character_in(ObjectDBFactory())
        for base, multiplier, intensity in grants:
            technique = TechniqueFactory(intensity=intensity)
            TechniqueCapabilityGrantFactory(
                technique=technique,
                capability=capability,
                base_value=base,
                intensity_multiplier=multiplier,
            )
            CharacterTechniqueFactory(character=sheet, technique=technique)

        self.assertEqual(
            get_effective_capability_value(sheet, capability),
            get_effective_capability_value(unknowing, capability),
        )


class ACastGrantsForAWhile(HypothesisTestCase):
    """A cast's self condition raises the value while it lasts, and only then.

    The severity is the formula ``TechniqueAppliedCondition.compute_severity``'s docstring
    states (base, plus a share of power, plus a step per success level above the minimum),
    and the spec of #5503: "Its severity scales with the cast's power and success level".
    The condition's effect is tenths of a level, so the level rises by that many tenths
    (#5350) and the value read from it rises with it.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_doubling_ladder()

    @settings(deadline=None, max_examples=30)
    @given(
        value=st.integers(min_value=1, max_value=8),
        base_severity=st.integers(min_value=1, max_value=4),
        success_level=st.integers(min_value=1, max_value=3),
        per_level=st.integers(min_value=0, max_value=2),
        scales=st.booleans(),
    )
    def test_value_rises_while_it_lasts(
        self, value: int, base_severity: int, success_level: int, per_level: int, scales: bool
    ) -> None:
        capability = CapabilityTypeFactory(innate_level_tenths=0)
        sheet, character = _character_in(ObjectDBFactory())
        sight = ConditionTemplateFactory()
        ConditionCapabilityEffectFactory(
            condition=sight, capability=capability, level_tenths=value, scales_with_severity=scales
        )
        technique = TechniqueFactory()
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=sight,
            target_kind=ConditionTargetKind.SELF,
            base_severity=base_severity,
            severity_per_extra_sl=per_level,
        )
        CharacterTechniqueFactory(character=sheet, technique=technique)
        before = get_effective_capability_level(sheet, capability)
        value_before = get_effective_capability_value(sheet, capability)

        apply_technique_conditions(
            technique=technique,
            success_level=success_level,
            effective_power=0,
            targets_by_kind={ConditionTargetKind.SELF: [character]},
            source_character=character,
        )
        severity = base_severity + per_level * (success_level - 1)
        scaled = value * severity if scales else value
        self.assertEqual(
            get_effective_capability_level(sheet, capability), before + Decimal(scaled) / 10
        )
        self.assertGreater(get_effective_capability_value(sheet, capability), value_before)

        remove_condition(character, sight)
        self.assertEqual(get_effective_capability_level(sheet, capability), before)
        self.assertEqual(get_effective_capability_value(sheet, capability), value_before)


class LackOfAnimaNeverGreysItOut(HypothesisTestCase):
    """An action a technique opens is offered at any anima, and taking it casts."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_check_resolution_tables()

    @settings(deadline=None, max_examples=20)
    @given(anima=st.integers(min_value=0, max_value=6))
    def test_offered_and_cast_at_any_anima(self, anima: int) -> None:
        room = ObjectDBFactory()
        sheet, character = _character_in(room)
        CharacterAnimaFactory(character=sheet, current=anima, maximum=10)
        capability = CapabilityTypeFactory(innate_level_tenths=0)
        technique = TechniqueFactory(intensity=1, control=1, anima_cost=4)
        TechniqueCapabilityGrantFactory(technique=technique, capability=capability, base_value=3)
        CharacterTechniqueFactory(character=sheet, technique=technique)
        wet = PropertyFactory()
        pool = ObjectDBFactory(location=room)
        ObjectPropertyFactory(object=pool, property=wet)
        template = ChallengeTemplateFactory(severity_level=0)
        ChallengeTemplatePropertyFactory(challenge_template=template, property=wet, value=1)
        application = ApplicationFactory(capability=capability, target_property=wet)
        approach = ChallengeApproachFactory(
            challenge_template=template, application=application, check_type=CheckTypeFactory()
        )
        instance = ChallengeInstanceFactory(
            template=template, location=room, target_object=pool, is_active=True, is_revealed=True
        )

        offered = [
            action
            for action in get_player_actions(character, with_cards=False)
            if action.ref.backend == ActionBackend.CHALLENGE
            and action.ref.approach_id == approach.pk
        ]
        self.assertEqual(len(offered), 1)
        self.assertTrue(offered[0].prerequisite_met)
        cost = preview_technique_anima_cost(character, technique).effective_cost
        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            dispatch_player_action(character, offered[0].ref, {})

        self.assertTrue(
            ChallengeInstance.objects.get(pk=instance.pk)
            .character_records.filter(character=sheet)
            .exists()
        )
        # The cast was paid: a shortfall overspends (into Soulfray), never refuses.
        self.assertEqual(CharacterAnima.objects.get(character=sheet).current, max(0, anima - cost))
